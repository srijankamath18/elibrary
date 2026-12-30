"""Staff area: dashboard, inventory, issuing/returns, members, reports."""

import csv
import hashlib
import io
from datetime import datetime, timedelta

from flask import (
    Blueprint,
    abort,
    current_app,
    flash,
    redirect,
    render_template,
    request,
    send_file,
    url_for,
)
from flask_login import current_user, login_required

from ..extensions import db
from ..forms import BookForm, IssueForm
from ..models import (
    COPY_AVAILABLE,
    COPY_HOLD,
    COPY_ISSUED,
    COPY_LOST,
    RES_PENDING,
    STAFF_ROLES,
    ActivityLog,
    Book,
    Copy,
    Loan,
    Reservation,
    User,
)
from ..services import (
    borrowing_blockers,
    cfg,
    issue_copy,
    return_loan,
    send_due_reminders,
)
from ..utils import make_barcode

admin = Blueprint("admin", __name__, url_prefix="/admin")


def staff_required(view):
    from functools import wraps

    from flask import abort

    @wraps(view)
    def wrapped(*args, **kwargs):
        if not current_user.is_authenticated:
            return current_app.login_manager.unauthorized()
        if current_user.role not in STAFF_ROLES:
            abort(403)
        return view(*args, **kwargs)

    return wrapped


# ---------------------------------------------------------------------------
# Dashboard
# ---------------------------------------------------------------------------
@admin.route("/")
@login_required
@staff_required
def dashboard():
    now = datetime.utcnow()
    active_loans = Loan.query.filter(Loan.returned_at.is_(None))
    overdue = [l for l in active_loans if l.is_overdue]
    pending_res = Reservation.query.filter_by(status=RES_PENDING).count()

    stats = {
        "members": User.query.filter_by(role="member").count(),
        "titles": Book.query.count(),
        "copies": Copy.query.count(),
        "issued": active_loans.count(),
        "overdue": len(overdue),
        "reservations": pending_res,
        "fines_due": db.session.query(db.func.coalesce(db.func.sum(User.fine_due), 0)).scalar(),
        "fines_paid": db.session.query(
            db.func.coalesce(db.func.sum(User.fines_paid), 0)
        ).scalar(),
    }

    # --- Chart data (rendered client-side with Chart.js) ---
    months = [(now - timedelta(days=30 * i)) for i in range(5, -1, -1)]
    labels, issued_series, returned_series = [], [], []
    for month in months:
        start = month.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
        end = (start + timedelta(days=32)).replace(day=1)
        labels.append(start.strftime("%b %y"))
        issued_series.append(
            Loan.query.filter(Loan.issued_at >= start, Loan.issued_at < end).count()
        )
        returned_series.append(
            Loan.query.filter(Loan.returned_at >= start, Loan.returned_at < end).count()
        )

    genre_rows = [
        [genre or "Uncategorised", count]
        for genre, count in db.session.query(Book.genre, db.func.count(Copy.id))
        .outerjoin(Copy)
        .group_by(Book.genre)
        .all()
    ]
    popular_rows = [
        [title, count]
        for title, count in db.session.query(Book.title, db.func.count(Loan.id))
        .join(Copy, Copy.book_id == Book.id)
        .join(Loan, Loan.copy_id == Copy.id)
        .group_by(Book.id)
        .order_by(db.func.count(Loan.id).desc())
        .limit(5)
        .all()
    ]

    activity = (
        ActivityLog.query.order_by(ActivityLog.created_at.desc()).limit(8).all()
    )

    return render_template(
        "admin/dashboard.html",
        stats=stats,
        chart_labels=labels,
        chart_issued=issued_series,
        chart_returned=returned_series,
        chart_genres=genre_rows,
        chart_popular=popular_rows,
        activity=activity,
        overdue_loans=overdue[:6],
    )


# ---------------------------------------------------------------------------
# Inventory
# ---------------------------------------------------------------------------
@admin.route("/books/isbn-lookup/<isbn>")
@login_required
@staff_required
def isbn_lookup(isbn: str):
    """Auto-fill book fields from the Google Books API (fails gracefully offline)."""
    import json as _json
    import urllib.parse
    import urllib.request

    from flask import jsonify
    from ..forms import GENRES

    clean = "".join(ch for ch in isbn if ch.isdigit() or ch == "X")
    if len(clean) not in (10, 13):
        return jsonify({"error": "Enter a valid 10- or 13-digit ISBN."}), 400

    url = "https://www.googleapis.com/books/v1/volumes?q=isbn:" + urllib.parse.quote(clean)
    try:
        with urllib.request.urlopen(url, timeout=5) as response:
            data = _json.load(response)
        info = data["items"][0]["volumeInfo"]
    except Exception as exc:
        return jsonify(
            {"error": "Could not reach Google Books (offline or ISBN not found).", "detail": str(exc)}
        ), 502

    published = str(info.get("publishedDate", ""))
    year = int(published[:4]) if published[:4].isdigit() else None
    category = (info.get("categories") or [""])[0].lower()
    genre = "Reference"
    for choice, _label in GENRES[1:]:
        if choice.lower() in category or category in choice.lower():
            genre = choice
            break

    return jsonify(
        {
            "isbn": clean,
            "title": info.get("title", ""),
            "author": (info.get("authors") or [""])[0],
            "publisher": info.get("publisher", ""),
            "year": year,
            "pages": info.get("pageCount"),
            "description": info.get("description", ""),
            "genre": genre,
        }
    )


@admin.route("/books")
@login_required
@staff_required
def book_list():
    q = request.args.get("q", "").strip()
    query = Book.query
    if q:
        pattern = f"%{q}%"
        query = query.filter(
            db.or_(Book.title.ilike(pattern), Book.author.ilike(pattern), Book.isbn.ilike(pattern))
        )
    books = query.order_by(Book.title).all()
    return render_template("admin/books.html", books=books, q=q)


@admin.route("/books/new", methods=["GET", "POST"])
@login_required
@staff_required
def book_new():
    form = BookForm()
    if form.validate_on_submit():
        book = Book(
            isbn=form.isbn.data.strip(),
            title=form.title.data.strip(),
            author=form.author.data.strip(),
            publisher=(form.publisher.data or "").strip(),
            genre=form.genre.data,
            language=(form.language.data or "English").strip(),
            year=form.year.data,
            pages=form.pages.data,
            description=(form.description.data or "").strip(),
            cover_hue=int(hashlib.md5(form.title.data.encode()).hexdigest()[:8], 16) % 360,
        )
        db.session.add(book)
        db.session.flush()
        for _ in range(form.extra_copies.data):
            _add_copy(book)
        ActivityLog.record("book-add", f"{book.title} ({book.total_copies} copies)", current_user)
        db.session.commit()
        flash(f"\"{book.title}\" added with {form.extra_copies.data} copies.", "success")
        return redirect(url_for("admin.book_list"))

    return render_template("admin/book_form.html", form=form, heading="Add book")


@admin.route("/books/<int:book_id>/edit", methods=["GET", "POST"])
@login_required
@staff_required
def book_edit(book_id: int):
    book = Book.query.get_or_404(book_id)
    form = BookForm(obj=book)
    form._book_id = book.id
    if form.validate_on_submit():
        # On the edit page extra_copies means "add this many more copies"
        extra = form.extra_copies.data or 0
        book.isbn = form.isbn.data.strip()
        book.title = form.title.data.strip()
        book.author = form.author.data.strip()
        book.publisher = (form.publisher.data or "").strip()
        book.genre = form.genre.data
        book.language = (form.language.data or "English").strip()
        book.year = form.year.data
        book.pages = form.pages.data
        book.description = (form.description.data or "").strip()
        for _ in range(extra):
            _add_copy(book)
        ActivityLog.record("book-edit", book.title, current_user)
        db.session.commit()
        flash("Book updated.", "success")
        return redirect(url_for("admin.book_list"))

    return render_template(
        "admin/book_form.html", form=form, heading=f"Edit: {book.title}", book=book
    )


@admin.route("/books/<int:book_id>/delete", methods=["POST"])
@login_required
@staff_required
def book_delete(book_id: int):
    book = Book.query.get_or_404(book_id)
    if Loan.query.filter(Loan.copy_id.in_([c.id for c in book.copies]), Loan.returned_at.is_(None)).count():
        flash("Cannot delete: copies of this book are currently issued.", "danger")
        return redirect(url_for("admin.book_list"))
    if Reservation.query.filter_by(book_id=book.id, status=RES_PENDING).count():
        flash("Cannot delete: members are waiting for this book.", "danger")
        return redirect(url_for("admin.book_list"))

    title = book.title
    db.session.delete(book)
    ActivityLog.record("book-delete", title, current_user)
    db.session.commit()
    flash(f"\"{title}\" removed from the catalogue.", "success")
    return redirect(url_for("admin.book_list"))


@admin.route("/books/<int:book_id>/copies", methods=["POST"])
@login_required
@staff_required
def add_copy(book_id: int):
    book = Book.query.get_or_404(book_id)
    count = request.form.get("count", 1, type=int)
    count = max(1, min(count, 20))
    for _ in range(count):
        _add_copy(book)
    ActivityLog.record("copy-add", f"{count} x {book.title}", current_user)
    db.session.commit()
    flash(f"{count} new cop{'y' if count == 1 else 'ies'} added.", "success")
    return redirect(url_for("admin.book_list"))


def _add_copy(book: Book) -> Copy:
    """Create a copy, generate its barcode, save it."""
    db.session.flush() if book.id is None else None
    sequence = (book.copies.count() or 0) + 1
    barcode_value = f"{book.isbn}-{sequence:02d}"
    # Ensure uniqueness even if a copy with that barcode already exists
    while Copy.query.filter_by(barcode=barcode_value).first():
        sequence += 1
        barcode_value = f"{book.isbn}-{sequence:02d}"

    copy = Copy(book=book, barcode=barcode_value, status=COPY_AVAILABLE)
    db.session.add(copy)
    db.session.flush()
    copy.barcode_image = make_barcode(copy.barcode)
    return copy


@admin.route("/copies/<int:copy_id>/label")
@login_required
@staff_required
def copy_label(copy_id: int):
    """Printable shelf label with the barcode."""
    copy = Copy.query.get_or_404(copy_id)
    return render_template("admin/copy_label.html", copy=copy)


@admin.route("/copies/<int:copy_id>/status", methods=["POST"])
@login_required
@staff_required
def copy_status(copy_id: int):
    copy = Copy.query.get_or_404(copy_id)
    new_status = request.form.get("status")
    if new_status not in (COPY_AVAILABLE, COPY_LOST):
        flash("Invalid status.", "danger")
    elif copy.status == COPY_ISSUED and new_status != COPY_ISSUED:
        flash("Return the book before changing its status.", "warning")
    else:
        copy.status = new_status
        if new_status == COPY_AVAILABLE:
            copy.hold_user_id = None
            copy.hold_until = None
        ActivityLog.record("copy-status", f"{copy.barcode} → {new_status}", current_user)
        db.session.commit()
        flash(f"Copy {copy.barcode} marked {new_status}.", "success")
    return redirect(url_for("admin.book_list"))


# ---------------------------------------------------------------------------
# Loans: issue / return / renew
# ---------------------------------------------------------------------------
@admin.route("/loans")
@login_required
@staff_required
def loan_list():
    status = request.args.get("status", "active")
    q = request.args.get("q", "").strip()

    query = Loan.query
    if status == "active":
        query = query.filter(Loan.returned_at.is_(None))
    elif status == "overdue":
        query = query.filter(
            Loan.returned_at.is_(None), Loan.due_at < datetime.utcnow()
        )
    elif status == "returned":
        query = query.filter(Loan.returned_at.isnot(None))

    if q:
        pattern = f"%{q}%"
        query = query.join(User).filter(
            db.or_(User.name.ilike(pattern), User.email.ilike(pattern))
        )

    rows = query.order_by(Loan.issued_at.desc()).limit(200).all()
    form = IssueForm(due_days=cfg("LOAN_PERIOD_DAYS", 14))
    return render_template("admin/loans.html", loans=rows, status=status, q=q, form=form)


@admin.route("/loans/issue", methods=["POST"])
@login_required
@staff_required
def issue():
    form = IssueForm()
    if not form.validate_on_submit():
        for field, errors in form.errors.items():
            flash(f"{field}: {' '.join(errors)}", "danger")
        return redirect(url_for("admin.loan_list"))

    member = User.query.filter_by(email=form.member_email.data.lower().strip()).first()
    if member is None:
        flash("No member found with that email.", "danger")
        return redirect(url_for("admin.loan_list"))

    copy = Copy.query.filter_by(barcode=form.barcode.data.strip()).first()
    if copy is None:
        flash(f"No copy found with barcode {form.barcode.data}.", "danger")
        return redirect(url_for("admin.loan_list"))

    ok, message = issue_copy(member, copy, days=form.due_days.data)
    flash(message, "success" if ok else "danger")
    return redirect(url_for("admin.loan_list"))


@admin.route("/loans/<int:loan_id>/return", methods=["POST"])
@login_required
@staff_required
def return_book(loan_id: int):
    loan = Loan.query.get_or_404(loan_id)
    ok, message, _fine = return_loan(loan)
    flash(message, "success" if ok else "warning")
    return redirect(request.referrer or url_for("admin.loan_list"))


@admin.route("/reservations")
@login_required
@staff_required
def reservation_list():
    rows = (
        Reservation.query.order_by(Reservation.created_at.asc()).limit(200).all()
    )
    return render_template("admin/reservations.html", reservations=rows)


@admin.route("/reservations/<int:reservation_id>/cancel", methods=["POST"])
@login_required
@staff_required
def reservation_cancel(reservation_id: int):
    from ..services import cancel_reservation

    reservation = Reservation.query.get_or_404(reservation_id)
    ok, message = cancel_reservation(reservation)
    flash(message, "success" if ok else "warning")
    return redirect(url_for("admin.reservation_list"))


# ---------------------------------------------------------------------------
# Members
# ---------------------------------------------------------------------------
@admin.route("/members")
@login_required
@staff_required
def member_list():
    q = request.args.get("q", "").strip()
    query = User.query.filter_by(role="member")
    if q:
        pattern = f"%{q}%"
        query = query.filter(
            db.or_(
                User.name.ilike(pattern),
                User.email.ilike(pattern),
                User.member_card_no.ilike(pattern),
            )
        )
    members = query.order_by(User.name).all()

    rows = []
    for m in members:
        rows.append(
            {
                "user": m,
                "active": m.active_loans.count(),
                "total": m.loans.count(),
            }
        )
    return render_template("admin/members.html", rows=rows, q=q)


@admin.route("/members/<int:user_id>/fine", methods=["POST"])
@login_required
@staff_required
def pay_fine(user_id: int):
    member = User.query.get_or_404(user_id)
    action = request.form.get("action")
    amount = request.form.get("amount", type=float) or 0.0

    if action == "pay":
        paid = min(amount, member.fine_due)
        if paid <= 0:
            flash("Enter an amount greater than zero.", "warning")
        else:
            member.fine_due = round(member.fine_due - paid, 2)
            member.fines_paid = round(member.fines_paid + paid, 2)
            ActivityLog.record(
                "fine-paid", f"₹{paid:.2f} from {member.name} ({member.email})", member
            )
            db.session.commit()
            flash(f"₹{paid:.2f} recorded as paid by {member.name}.", "success")
    elif action == "block":
        member.is_active = not member.is_active
        ActivityLog.record(
            "member-block" if not member.is_active else "member-unblock",
            member.email,
            member,
        )
        db.session.commit()
        flash(
            f"{member.name} has been "
            + ("blocked." if not member.is_active else "reinstated."),
            "info",
        )
    return redirect(url_for("admin.member_list"))


# ---------------------------------------------------------------------------
# Reports
# ---------------------------------------------------------------------------
@admin.route("/reports")
@login_required
@staff_required
def reports():
    now = datetime.utcnow()
    month_start = now.replace(day=1, hour=0, minute=0, second=0, microsecond=0)

    issued_this_month = Loan.query.filter(Loan.issued_at >= month_start).count()
    returned_this_month = Loan.query.filter(Loan.returned_at >= month_start).count()
    overdue_rows = (
        Loan.query.filter(Loan.returned_at.is_(None), Loan.due_at < now)
        .order_by(Loan.due_at.asc())
        .all()
    )
    fine_rows = [u for u in User.query.filter(User.fine_due > 0).all()]

    top_books = [
        [title, count]
        for title, count in db.session.query(Book.title, db.func.count(Loan.id).label("issues"))
        .join(Copy, Copy.book_id == Book.id)
        .join(Loan, Loan.copy_id == Copy.id)
        .group_by(Book.id)
        .order_by(db.func.count(Loan.id).desc())
        .limit(10)
        .all()
    ]

    genre_rows = [
        [genre or "Uncategorised", count]
        for genre, count in db.session.query(Book.genre, db.func.count(Loan.id))
        .join(Copy, Copy.book_id == Book.id)
        .join(Loan, Loan.copy_id == Copy.id)
        .group_by(Book.genre)
        .all()
    ]

    return render_template(
        "admin/reports.html",
        issued_this_month=issued_this_month,
        returned_this_month=returned_this_month,
        overdue=overdue_rows,
        fine_rows=fine_rows,
        top_books=top_books,
        genre_rows=genre_rows,
        total_fines_due=sum(u.fine_due for u in fine_rows),
        total_fines_paid=db.session.query(
            db.func.coalesce(db.func.sum(User.fines_paid), 0)
        ).scalar(),
    )


def _csv_response(filename: str, header: list, rows: list):
    buffer = io.StringIO()
    writer = csv.writer(buffer)
    writer.writerow(header)
    writer.writerows(rows)
    data = buffer.getvalue().encode("utf-8-sig")  # BOM => opens cleanly in Excel
    return send_file(
        io.BytesIO(data),
        mimetype="text/csv",
        as_attachment=True,
        download_name=filename,
    )


@admin.route("/export/overdue.csv")
@login_required
@staff_required
def export_overdue():
    rows = [
        (
            loan.member.member_card_no,
            loan.member.name,
            loan.member.email,
            loan.copy.book.title,
            loan.copy.barcode,
            loan.issued_at.strftime("%Y-%m-%d"),
            loan.due_at.strftime("%Y-%m-%d"),
            loan.days_overdue,
            round(loan.days_overdue * cfg("FINE_PER_DAY", 5), 2),
        )
        for loan in Loan.query.filter(
            Loan.returned_at.is_(None), Loan.due_at < datetime.utcnow()
        ).all()
    ]
    return _csv_response(
        "overdue-books.csv",
        ["Card no", "Member", "Email", "Title", "Barcode", "Issued", "Due", "Days overdue", "Fine"],
        rows,
    )


@admin.route("/export/inventory.csv")
@login_required
@staff_required
def export_inventory():
    rows = [
        (
            book.isbn,
            book.title,
            book.author,
            book.genre,
            book.total_copies,
            book.available_copies,
            book.issued_copies,
        )
        for book in Book.query.order_by(Book.title).all()
    ]
    return _csv_response(
        "inventory.csv",
        ["ISBN", "Title", "Author", "Genre", "Copies", "Available", "Issued"],
        rows,
    )


@admin.route("/export/fines.csv")
@login_required
@staff_required
def export_fines():
    rows = [
        (u.member_card_no, u.name, u.email, round(u.fine_due, 2), round(u.fines_paid, 2))
        for u in User.query.filter(User.fine_due > 0).order_by(User.fine_due.desc()).all()
    ]
    return _csv_response(
        "fines.csv", ["Card no", "Member", "Email", "Due", "Paid"], rows
    )


@admin.route("/reminders", methods=["POST"])
@login_required
@staff_required
def reminders():
    count = send_due_reminders()
    flash(
        f"{count} reminder e-mail(s) sent."
        if count
        else "No due/overdue books need a reminder right now.",
        "info",
    )
    return redirect(request.referrer or url_for("admin.dashboard"))
