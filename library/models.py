"""Database models for the E-Library.

Entity relationship summary:

    User 1---* Loan *---1 Copy *---1 Book
    User 1---* Reservation *---1 Book
    User 1---* ActivityLog
"""

from datetime import datetime, date
import secrets

from flask_login import UserMixin
from werkzeug.security import check_password_hash, generate_password_hash
from sqlalchemy.orm import validates

from .extensions import db, login_manager

# ---------------------------------------------------------------------------
# Role constants
# ---------------------------------------------------------------------------
ROLE_ADMIN = "admin"
ROLE_LIBRARIAN = "librarian"
ROLE_MEMBER = "member"
STAFF_ROLES = (ROLE_ADMIN, ROLE_LIBRARIAN)

# Copy status constants
COPY_AVAILABLE = "available"
COPY_ISSUED = "issued"
COPY_HOLD = "hold"        # reserved and waiting for the member to collect it
COPY_LOST = "lost"


class CopyStatus:
    """String constants with a nice label for templates."""

    AVAILABLE = COPY_AVAILABLE
    ISSUED = COPY_ISSUED
    HOLD = COPY_HOLD
    LOST = COPY_LOST

    LABELS = {
        AVAILABLE: "Available",
        ISSUED: "Issued",
        HOLD: "On hold",
        LOST: "Lost",
    }

    @classmethod
    def label(cls, status: str) -> str:
        return cls.LABELS.get(status, status.title())

# Loan status constants
LOAN_ISSUED = "issued"
LOAN_RETURNED = "returned"

# Reservation status constants
RES_PENDING = "pending"
RES_FULFILLED = "fulfilled"
RES_CANCELLED = "cancelled"


def _new_api_token() -> str:
    """Fresh random token used to authenticate REST API calls."""
    return secrets.token_urlsafe(32)


class User(UserMixin, db.Model):
    """A library member, librarian or administrator."""

    __tablename__ = "users"

    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(120), nullable=False)
    email = db.Column(db.String(120), unique=True, nullable=False, index=True)
    password_hash = db.Column(db.String(255), nullable=False)
    role = db.Column(db.String(20), nullable=False, default=ROLE_MEMBER)
    phone = db.Column(db.String(20))
    member_card_no = db.Column(db.String(20), unique=True, index=True)
    card_qr = db.Column(db.String(255))          # path to the generated QR image
    api_token = db.Column(db.String(64), unique=True, index=True, default=_new_api_token)
    fine_due = db.Column(db.Float, default=0.0, nullable=False)   # unpaid fines
    fines_paid = db.Column(db.Float, default=0.0, nullable=False) # lifetime paid
    is_active = db.Column(db.Boolean, default=True, nullable=False)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)

    loans = db.relationship("Loan", back_populates="member", lazy="dynamic")
    reservations = db.relationship(
        "Reservation", back_populates="member", lazy="dynamic"
    )
    reviews = db.relationship("Review", back_populates="user", lazy="dynamic")

    # --- helpers ---------------------------------------------------------
    @property
    def is_staff(self):
        return self.role in STAFF_ROLES

    def set_password(self, raw_password: str) -> None:
        self.password_hash = generate_password_hash(raw_password)

    def check_password(self, raw_password: str) -> bool:
        return check_password_hash(self.password_hash, raw_password)

    @validates("api_token")
    def _fill_empty_api_token(self, key, value):
        """Whenever the token is empty/None, generate a new one automatically."""
        return value.strip() if isinstance(value, str) and value.strip() else _new_api_token()

    def rotate_api_token(self) -> str:
        """Revoke the old token and issue a new one."""
        self.api_token = None       # validator fills in a fresh token
        return self.api_token

    @property
    def active_loans(self):
        return self.loans.filter(Loan.returned_at.is_(None))

    def __repr__(self):  # pragma: no cover
        return f"<User {self.email} ({self.role})>"


@login_manager.user_loader
def load_user(user_id: str):
    return db.session.get(User, int(user_id))


class Book(db.Model):
    """A bibliographic record (title-level). Copies are physical items."""

    __tablename__ = "books"

    id = db.Column(db.Integer, primary_key=True)
    isbn = db.Column(db.String(20), unique=True, nullable=False)
    title = db.Column(db.String(255), nullable=False, index=True)
    author = db.Column(db.String(120), nullable=False, index=True)
    publisher = db.Column(db.String(120))
    genre = db.Column(db.String(60), index=True)
    language = db.Column(db.String(30), default="English")
    year = db.Column(db.Integer)
    pages = db.Column(db.Integer)
    description = db.Column(db.Text)
    cover_hue = db.Column(db.Integer, default=210)  # used for the CSS cover art
    added_at = db.Column(db.DateTime, default=datetime.utcnow)

    copies = db.relationship(
        "Copy",
        back_populates="book",
        cascade="all, delete-orphan",
        lazy="dynamic",
    )

    # --- derived fields --------------------------------------------------
    @property
    def total_copies(self):
        return self.copies.count()

    @property
    def issued_copies(self):
        return self.copies.filter_by(status=COPY_ISSUED).count()

    @property
    def available_copies(self):
        """Copies a member can borrow right now (held copies don't count)."""
        from .services import is_copy_free  # local import: circular by design

        return sum(1 for c in self.copies if is_copy_free(c))

    @property
    def is_available(self):
        return self.available_copies > 0

    @property
    def pending_reservations(self):
        return self.reservations.filter_by(status=RES_PENDING).count()

    # --- ratings --------------------------------------------------------
    reviews = db.relationship(
        "Review", back_populates="book", cascade="all, delete-orphan", lazy="dynamic"
    )

    @property
    def rating_count(self) -> int:
        return self.reviews.count()

    @property
    def average_rating(self) -> float:
        """Average of the ratings, rounded to one decimal (0.0 when unrated)."""
        total = sum(r.rating for r in self.reviews)
        count = self.rating_count
        return round(total / count, 1) if count else 0.0

    def __repr__(self):  # pragma: no cover
        return f"<Book {self.title!r}>"


class Reservation(db.Model):
    """A member's place in the queue for a book that is fully issued."""

    __tablename__ = "reservations"

    id = db.Column(db.Integer, primary_key=True)
    book_id = db.Column(db.Integer, db.ForeignKey("books.id"), nullable=False)
    user_id = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=False)
    status = db.Column(db.String(20), default=RES_PENDING, index=True)
    created_at = db.Column(db.DateTime, default=datetime.utcnow, index=True)
    notified_at = db.Column(db.DateTime)
    fulfilled_at = db.Column(db.DateTime)
    cancelled_at = db.Column(db.DateTime)

    book = db.relationship("Book", back_populates="reservations")
    member = db.relationship("User", back_populates="reservations")

    @property
    def queue_position(self):
        """1-based position of this reservation inside its book's queue."""
        earlier = (
            Reservation.query.filter_by(book_id=self.book_id, status=RES_PENDING)
            .filter(Reservation.created_at <= self.created_at)
            .count()
        )
        return earlier

    @property
    def age_days(self):
        return (datetime.utcnow() - self.created_at).days

    def __repr__(self):  # pragma: no cover
        return f"<Reservation book={self.book_id} user={self.user_id} {self.status}>"


# Book.reservations needs the relationship defined above
Book.reservations = db.relationship(
    "Reservation", back_populates="book", lazy="dynamic"
)


class Copy(db.Model):
    """One physical copy (item) of a book, carrying a barcode."""

    __tablename__ = "copies"

    id = db.Column(db.Integer, primary_key=True)
    book_id = db.Column(db.Integer, db.ForeignKey("books.id"), nullable=False)
    barcode = db.Column(db.String(40), unique=True, nullable=False)
    barcode_image = db.Column(db.String(255))   # relative path under /static
    status = db.Column(db.String(20), default=COPY_AVAILABLE, index=True)
    hold_user_id = db.Column(db.Integer, db.ForeignKey("users.id"))
    hold_until = db.Column(db.DateTime)
    condition = db.Column(db.String(30), default="Good")
    added_at = db.Column(db.DateTime, default=datetime.utcnow)

    book = db.relationship("Book", back_populates="copies")
    hold_user = db.relationship("User", foreign_keys=[hold_user_id])
    loan_history = db.relationship("Loan", back_populates="copy", lazy="dynamic")

    def __repr__(self):  # pragma: no cover
        return f"<Copy {self.barcode} ({self.status})>"


class Loan(db.Model):
    """An issue/return transaction for one copy."""

    __tablename__ = "loans"

    id = db.Column(db.Integer, primary_key=True)
    copy_id = db.Column(db.Integer, db.ForeignKey("copies.id"), nullable=False)
    user_id = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=False)
    issued_at = db.Column(db.DateTime, default=datetime.utcnow, index=True)
    due_at = db.Column(db.DateTime, nullable=False, index=True)
    returned_at = db.Column(db.DateTime)
    renewals = db.Column(db.Integer, default=0, nullable=False)
    fine_amount = db.Column(db.Float, default=0.0, nullable=False)
    reminder_sent_at = db.Column(db.DateTime)
    due_reminder_sent_at = db.Column(db.DateTime)

    copy = db.relationship("Copy", back_populates="loan_history")
    member = db.relationship("User", back_populates="loans")

    # --- derived fields --------------------------------------------------
    @property
    def is_returned(self):
        return self.returned_at is not None

    @property
    def days_overdue(self):
        if self.is_returned:
            end = self.returned_at
        else:
            end = datetime.utcnow()
        delta = end - self.due_at
        return max(0, delta.days)

    @property
    def is_overdue(self):
        return not self.is_returned and datetime.utcnow() > self.due_at

    @property
    def days_left(self):
        return (self.due_at - datetime.utcnow()).days

    @property
    def status(self):
        if self.is_returned:
            return LOAN_RETURNED
        return "overdue" if self.is_overdue else LOAN_ISSUED

    @property
    def title(self):
        return self.copy.book.title

    def __repr__(self):  # pragma: no cover
        return f"<Loan #{self.id} copy={self.copy_id} {self.status}>"


class ActivityLog(db.Model):
    """Audit trail - nice to show on the admin dashboard."""

    __tablename__ = "activity_logs"

    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey("users.id"))
    action = db.Column(db.String(40), nullable=False, index=True)
    detail = db.Column(db.String(255))
    created_at = db.Column(db.DateTime, default=datetime.utcnow, index=True)

    user = db.relationship("User")

    @classmethod
    def record(cls, action: str, detail: str = "", user=None):
        """Append an entry to the audit trail (caller must commit)."""
        entry = cls(action=action, detail=detail, user=user)
        db.session.add(entry)
        return entry

    def __repr__(self):  # pragma: no cover
        return f"<Log {self.action}: {self.detail}>"


class Review(db.Model):
    """A member's rating (1-5) and comment for a book.

    One review per member per book (enforced by the unique constraint).
    """

    __tablename__ = "reviews"
    __table_args__ = (
        db.UniqueConstraint("book_id", "user_id", name="uq_review_book_user"),
    )

    id = db.Column(db.Integer, primary_key=True)
    book_id = db.Column(db.Integer, db.ForeignKey("books.id"), nullable=False, index=True)
    user_id = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=False, index=True)
    rating = db.Column(db.Integer, nullable=False)
    comment = db.Column(db.Text)
    created_at = db.Column(db.DateTime, default=datetime.utcnow, index=True)

    book = db.relationship("Book", back_populates="reviews")
    user = db.relationship("User", back_populates="reviews")

    @property
    def stars(self) -> list[int]:
        return list(range(1, 6))

    def __repr__(self):  # pragma: no cover
        return f"<Review book={self.book_id} user={self.user_id} {self.rating}/5>"
