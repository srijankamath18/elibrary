"""Business logic: issuing, returning, fines, reservations and e-mail.

Everything that changes library state lives here so the route handlers stay
thin (and so the logic is easy to explain in the viva).
"""

from datetime import datetime, timedelta
import sys

from flask import current_app
from flask_login import current_user

from .extensions import db
from .models import (
    COPY_AVAILABLE,
    COPY_HOLD,
    COPY_ISSUED,
    COPY_LOST,
    RES_CANCELLED,
    RES_FULFILLED,
    RES_PENDING,
    ActivityLog,
    Book,
    Copy,
    Loan,
    Reservation,
    User,
)
from .utils import make_qr


# ---------------------------------------------------------------------------
# Configuration helpers
# ---------------------------------------------------------------------------
def cfg(key: str, default=None):
    return current_app.config.get(key, default)


# ---------------------------------------------------------------------------
# Availability helpers
# ---------------------------------------------------------------------------
def is_copy_free(copy: Copy) -> bool:
    """True when this copy can be issued to *someone* right now."""
    if copy.status == COPY_AVAILABLE:
        return True
    if copy.status == COPY_HOLD and copy.hold_until and copy.hold_until < datetime.utcnow():
        return True  # the reserved member never collected it
    return False


def release_expired_holds() -> int:
    """Put unclaimed reservations back into circulation."""
    now = datetime.utcnow()
    expired = Copy.query.filter(
        Copy.status == COPY_HOLD,
        Copy.hold_until.isnot(None),
        Copy.hold_until < now,
    ).all()
    for copy in expired:
        copy.status = COPY_AVAILABLE
        copy.hold_user_id = None
        copy.hold_until = None
    if expired:
        db.session.commit()
    return len(expired)


def first_free_copy(book: Book) -> Copy | None:
    for copy in book.copies:
        if copy.status == COPY_LOST:
            continue
        if is_copy_free(copy):
            return copy
    return None


# ---------------------------------------------------------------------------
# Borrowing rules
# ---------------------------------------------------------------------------
def borrowing_blockers(user: User) -> list[str]:
    """Return a list of human-readable reasons why `user` cannot borrow."""
    reasons = []
    if not user.is_active:
        reasons.append("Your membership card has been blocked. Contact the library.")
    if user.fine_due > 0:
        reasons.append(
            f"Unpaid fine of ₹{user.fine_due:.2f}. Please clear it first."
        )
    active = user.active_loans.count()
    max_loans = cfg("MAX_LOANS_PER_MEMBER", 3)
    if active >= max_loans:
        reasons.append(
            f"Loan limit reached ({active}/{max_loans} books issued to you)."
        )
    return reasons


def issue_copy(user: User, copy: Copy, days: int | None = None) -> tuple[bool, str]:
    """Issue `copy` to `user`. Returns (ok, message)."""
    days = days or cfg("LOAN_PERIOD_DAYS", 14)

    blockers = borrowing_blockers(user)
    if blockers:
        return False, " ".join(blockers)

    if copy.status == COPY_LOST:
        return False, "That copy is marked lost."
    if copy.status == COPY_ISSUED:
        return False, "That copy is already issued to someone else."
    if copy.status == COPY_HOLD and copy.hold_user_id != user.id:
        if copy.hold_until and copy.hold_until >= datetime.utcnow():
            return False, "That copy is on hold for another member."
        copy.status = COPY_AVAILABLE

    # If the copy was reserved for this member, close the reservation.
    reservation = Reservation.query.filter_by(
        book_id=copy.book_id, user_id=user.id, status=RES_PENDING
    ).first()
    if reservation:
        reservation.status = RES_FULFILLED
        reservation.fulfilled_at = datetime.utcnow()

    now = datetime.utcnow()
    loan = Loan(
        copy=copy,
        member=user,
        issued_at=now,
        due_at=now + timedelta(days=days),
    )
    copy.status = COPY_ISSUED
    copy.hold_user_id = None
    copy.hold_until = None
    db.session.add(loan)
    ActivityLog.record(
        "issue", f"{copy.book.title} → {user.name} (due {loan.due_at:%d %b %Y})", user
    )
    db.session.commit()

    send_email(
        to=user.email,
        subject=f"Book issued: {copy.book.title}",
        body=(
            f"Dear {user.name},\n\n"
            f"You have borrowed \"{copy.book.title}\" by {copy.book.author}.\n"
            f"Barcode: {copy.barcode}\n"
            f"Issued on : {loan.issued_at:%d %b %Y}\n"
            f"Due on    : {loan.due_at:%d %b %Y}\n\n"
            f"Late returns attract a fine of ₹{cfg('FINE_PER_DAY', 5)} per day.\n\n"
            f"— E-Library"
        ),
    )
    return True, f"Book issued to {user.name}. Due {loan.due_at:%d %b %Y}."


def return_loan(loan: Loan) -> tuple[bool, str, float]:
    """Return the copy behind `loan`, compute the fine, free the slot."""
    if loan.returned_at:
        return False, "This loan was already returned.", 0.0

    now = datetime.utcnow()
    loan.returned_at = now
    fine = loan.days_overdue * cfg("FINE_PER_DAY", 5)
    loan.fine_amount = round(fine, 2)

    if fine > 0:
        loan.member.fine_due = round(loan.member.fine_due + fine, 2)

    copy = loan.copy
    copy.status = COPY_AVAILABLE
    copy.hold_user_id = None
    copy.hold_until = None

    ActivityLog.record(
        "return",
        f"{copy.book.title} ← {loan.member.name}"
        + (f" | fine ₹{fine:.2f}" if fine else ""),
        loan.member,
    )
    db.session.commit()

    message = f"Returned \"{copy.book.title}\"."
    if fine > 0:
        message += f" Fine of ₹{fine:.2f} added."

    # Hand the copy to the next member waiting in the reservation queue.
    hold_message = _fulfil_next_reservation(copy.book)

    if fine > 0:
        send_email(
            to=loan.member.email,
            subject=f"Overdue notice: {copy.book.title}",
            body=(
                f"Dear {loan.member.name},\n\n"
                f"\"{copy.book.title}\" was returned {loan.days_overdue} day(s) late.\n"
                f"Fine payable: ₹{fine:.2f}\n"
                f"Total outstanding: ₹{loan.member.fine_due:.2f}\n\n"
                f"Please clear your dues at the library counter.\n\n— E-Library"
            ),
        )

    return True, message + (" " + hold_message if hold_message else ""), fine


def renew_loan(loan: Loan) -> tuple[bool, str]:
    """Extend a loan, but not if someone is waiting for it."""
    if loan.returned_at:
        return False, "This loan has already been returned."
    if loan.renewals >= cfg("MAX_RENEWALS", 1):
        return False, "Maximum renewals already used."
    if loan.copy.book.pending_reservations:
        return False, "Cannot renew - another member is waiting for this book."
    if loan.is_overdue:
        return False, "Cannot renew an overdue book. Please return/renew at the counter."

    loan.renewals += 1
    loan.due_at = datetime.utcnow() + timedelta(days=cfg("LOAN_PERIOD_DAYS", 14))
    ActivityLog.record("renew", f"{loan.copy.book.title} → {loan.member.name}", loan.member)
    db.session.commit()
    return True, f"Renewed. New due date {loan.due_at:%d %b %Y}."


# ---------------------------------------------------------------------------
# Reservations
# ---------------------------------------------------------------------------
def place_reservation(user: User, book: Book) -> tuple[bool, str]:
    """Add `user` to the queue for `book`."""
    if book.is_available:
        return False, "A copy is available right now - just borrow it!"

    existing = Reservation.query.filter_by(
        book_id=book.id, user_id=user.id, status=RES_PENDING
    ).first()
    if existing:
        return False, "You are already in the queue for this book."

    active = Reservation.query.filter_by(
        book_id=book.id, user_id=user.id, status=RES_FULFILLED
    ).filter(Reservation.fulfilled_at >= datetime.utcnow() - timedelta(days=1)).first()
    if active:
        return False, "You already have a copy of this book on hold."

    reservation = Reservation(book=book, member=user)
    db.session.add(reservation)
    ActivityLog.record("reserve", f"{book.title} → queue for {user.name}", user)
    db.session.commit()

    position = reservation.queue_position
    send_email(
        to=user.email,
        subject=f"Reservation placed: {book.title}",
        body=(
            f"Dear {user.name},\n\n"
            f"You are #{position} in the queue for \"{book.title}\".\n"
            f"We will e-mail you as soon as a copy is free.\n\n— E-Library"
        ),
    )
    return True, f"You are number {position} in the queue for \"{book.title}\"."


def cancel_reservation(reservation: Reservation) -> tuple[bool, str]:
    if reservation.status != RES_PENDING:
        return False, "This reservation is no longer pending."
    if reservation.status == RES_FULFILLED:
        return False, "This book is already on hold for you."

    # If this member held a copy, release it back to the queue.
    held = Copy.query.filter_by(
        book_id=reservation.book_id,
        status=COPY_HOLD,
        hold_user_id=reservation.user_id,
    ).first()
    if held:
        held.status = COPY_AVAILABLE
        held.hold_user_id = None
        held.hold_until = None

    reservation.status = RES_CANCELLED
    reservation.cancelled_at = datetime.utcnow()
    ActivityLog.record("reserve-cancel", reservation.book.title, reservation.member)
    db.session.commit()
    _fulfil_next_reservation(reservation.book)
    return True, "Reservation cancelled."


def _fulfil_next_reservation(book: Book) -> str:
    """Give a free copy to the first eligible member in the queue."""
    free = first_free_copy(book)
    if free is None:
        return ""

    pending = (
        Reservation.query.filter_by(book_id=book.id, status=RES_PENDING)
        .order_by(Reservation.created_at.asc())
        .all()
    )
    for reservation in pending:
        if borrowing_blockers(reservation.member):
            continue  # skip members who currently cannot borrow
        reservation.status = RES_FULFILLED
        reservation.fulfilled_at = datetime.utcnow()
        reservation.notified_at = datetime.utcnow()
        free.status = COPY_HOLD
        free.hold_user_id = reservation.member.id
        free.hold_until = datetime.utcnow() + timedelta(
            days=cfg("RESERVATION_HOLD_DAYS", 2)
        )
        db.session.commit()

        send_email(
            to=reservation.member.email,
            subject=f"Book ready for pickup: {book.title}",
            body=(
                f"Dear {reservation.member.name},\n\n"
                f"A copy of \"{book.title}\" is now reserved for you.\n"
                f"Pick it up within {cfg('RESERVATION_HOLD_DAYS', 2)} days from the "
                f"library counter.\n\n— E-Library"
            ),
        )
        return f"Next in queue: {reservation.member.name} has been notified."

    return ""


# ---------------------------------------------------------------------------
# E-mail
# ---------------------------------------------------------------------------
def _safe_print(text: str) -> None:
    """Print to a console that may not support every character (Windows cp1252)."""
    try:
        print(text)
    except UnicodeEncodeError:
        encoding = getattr(sys.stdout, "encoding", None) or "utf-8"
        print(text.encode(encoding, errors="replace").decode(encoding))


def send_email(to: str, subject: str, body: str) -> bool:
    """Send an e-mail via SMTP.

    If SMTP is not configured (the default while developing), the message is
    printed to the console instead so demos still "show" the feature.
    """
    log = current_app.logger
    if not cfg("MAIL_SERVER") or cfg("MAIL_SUPPRESS_SEND", True):
        log.info("--- EMAIL (not sent - SMTP disabled) ---")
        log.info("To: %s | Subject: %s", to, subject)
        _safe_print(f"\n[email] To: {to} | {subject}\n{body}\n")
        return False

    import smtplib
    from email.message import EmailMessage

    message = EmailMessage()
    message["From"] = cfg("MAIL_FROM")
    message["To"] = to
    message["Subject"] = subject
    message.set_content(body)

    try:
        with smtplib.SMTP(cfg("MAIL_SERVER"), cfg("MAIL_PORT", 587)) as server:
            if cfg("MAIL_USE_TLS", True):
                server.starttls()
            if cfg("MAIL_USERNAME"):
                server.login(cfg("MAIL_USERNAME"), cfg("MAIL_PASSWORD"))
            server.send_message(message)
        return True
    except Exception as exc:  # pragma: no cover - depends on the network
        log.warning("E-mail to %s failed: %s", to, exc)
        return False


# ---------------------------------------------------------------------------
# Reports / reminders
# ---------------------------------------------------------------------------
def send_due_reminders() -> int:
    """E-mail members whose books are due soon or already overdue."""
    now = datetime.utcnow()
    sent = 0

    due_soon = Loan.query.filter(
        Loan.returned_at.is_(None),
        Loan.due_at > now,
        Loan.due_at <= now + timedelta(days=cfg("REMIND_BEFORE_DAYS", 2)),
        Loan.due_reminder_sent_at.is_(None),
    ).all()

    for loan in due_soon:
        send_email(
            to=loan.member.email,
            subject=f"Due soon: {loan.title}",
            body=(
                f"Dear {loan.member.name},\n\n"
                f"\"{loan.title}\" is due on {loan.due_at:%d %b %Y}.\n"
                f"Renew or return it to avoid a fine of ₹{cfg('FINE_PER_DAY', 5)}/day.\n\n"
                f"— E-Library"
            ),
        )
        loan.due_reminder_sent_at = now
        sent += 1

    overdue = Loan.query.filter(
        Loan.returned_at.is_(None),
        Loan.due_at < now,
        Loan.reminder_sent_at.is_(None),
    ).all()

    for loan in overdue:
        send_email(
            to=loan.member.email,
            subject=f"OVERDUE: {loan.title}",
            body=(
                f"Dear {loan.member.name},\n\n"
                f"\"{loan.title}\" was due on {loan.due_at:%d %b %Y} and is now "
                f"{loan.days_overdue} day(s) overdue.\n"
                f"Fine so far: ₹{loan.days_overdue * cfg('FINE_PER_DAY', 5):.2f}\n\n"
                f"— E-Library"
            ),
        )
        loan.reminder_sent_at = now
        sent += 1

    db.session.commit()
    return sent
