"""Public catalogue: home page, search/filter, book detail, reviews."""

from datetime import datetime

from flask import Blueprint, flash, redirect, render_template, request, url_for
from flask_login import current_user, login_required

from ..extensions import db
from ..models import COPY_AVAILABLE, ActivityLog, Book, Copy, Review
from ..forms import ReviewForm

books = Blueprint("books", __name__)

SORTS = {
    "title": ("Title A-Z", Book.title.asc()),
    "author": ("Author A-Z", Book.author.asc()),
    "newest": ("Recently added", Book.added_at.desc()),
}


@books.route("/")
def index():
    recent = Book.query.order_by(Book.added_at.desc()).limit(6).all()
    stats = {
        "titles": Book.query.count(),
        "copies": sum(b.total_copies for b in Book.query.all()),
        "available": sum(b.available_copies for b in Book.query.all()),
    }
    return render_template("index.html", recent=recent, stats=stats)


@books.route("/books")
def catalogue():
    page = request.args.get("page", 1, type=int)
    q = request.args.get("q", "").strip()
    genre = request.args.get("genre", "").strip()
    availability = request.args.get("availability", "").strip()
    sort = request.args.get("sort", "title")
    language = request.args.get("language", "").strip()

    query = Book.query

    if q:
        pattern = f"%{q}%"
        query = query.filter(
            db.or_(
                Book.title.ilike(pattern),
                Book.author.ilike(pattern),
                Book.isbn.ilike(pattern),
            )
        )
    if genre:
        query = query.filter(Book.genre == genre)
    if language:
        query = query.filter(Book.language == language)

    _, order = SORTS.get(sort, SORTS["title"])
    query = query.order_by(order)

    pagination = query.paginate(page=page, per_page=12, error_out=False)

    if availability == "available":
        shown = [b for b in pagination.items if b.is_available]
    elif availability == "issued":
        shown = [b for b in pagination.items if not b.is_available]
    else:
        shown = pagination.items

    genres = sorted(
        {row[0] for row in Book.query.with_entities(Book.genre).distinct() if row[0]}
    )
    languages = sorted(
        {
            row[0]
            for row in Book.query.with_entities(Book.language).distinct()
            if row[0]
        }
    )

    return render_template(
        "books/catalogue.html",
        books=shown,
        pagination=pagination,
        q=q,
        genre=genre,
        availability=availability,
        sort=sort,
        language=language,
        genres=genres,
        languages=languages,
        sort_labels={k: v[0] for k, v in SORTS.items()},
    )


@books.route("/books/<int:book_id>", methods=["GET"])
def detail(book_id: int):
    book = Book.query.get_or_404(book_id)
    # Available copies first, then the rest - handy for staff at the counter.
    copies = sorted(book.copies.all(), key=lambda c: (c.status != COPY_AVAILABLE, c.id))
    review_form = ReviewForm() if current_user.is_authenticated else None
    my_review = None
    if current_user.is_authenticated:
        my_review = Review.query.filter_by(
            book_id=book.id, user_id=current_user.id
        ).first()
        if my_review and review_form:
            review_form.rating.data = str(my_review.rating)
            review_form.comment.data = my_review.comment
    reviews = book.reviews.order_by(Review.created_at.desc()).all()
    return render_template(
        "books/detail.html",
        book=book,
        copies=copies,
        review_form=review_form,
        my_review=my_review,
        reviews=reviews,
    )


@books.route("/books/<int:book_id>/reviews", methods=["POST"])
@login_required
def post_review(book_id: int):
    """Post (or update) the logged-in member's review of a book."""
    book = Book.query.get_or_404(book_id)
    form = ReviewForm()
    if not form.validate_on_submit():
        for field, errors in form.errors.items():
            flash(f"{field}: {' '.join(errors)}", "danger")
        return redirect(url_for("books.detail", book_id=book_id))

    review = Review.query.filter_by(book_id=book.id, user_id=current_user.id).first()
    new_review = review is None
    if review is None:
        review = Review(book=book, user=current_user)
        db.session.add(review)

    review.rating = int(form.rating.data)
    review.comment = (form.comment.data or "").strip() or None
    review.created_at = datetime.utcnow()  # keep the newest on top when edited
    ActivityLog.record(
        "review", f"{review.rating}/5 for {book.title} by {current_user.name}", current_user
    )
    db.session.commit()

    flash(
        f"{'Thanks for the review!' if new_review else 'Your review was updated.'}",
        "success",
    )
    return redirect(url_for("books.detail", book_id=book_id))
