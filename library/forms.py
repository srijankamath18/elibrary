"""WTForms used across the application.

Using forms keeps validation consistent and gives us CSRF protection for free.
"""

from flask_wtf import FlaskForm
from wtforms import (
    BooleanField,
    IntegerField,
    PasswordField,
    SelectField,
    StringField,
    SubmitField,
    TextAreaField,
)
from wtforms.validators import (
    DataRequired,
    Email,
    EqualTo,
    Length,
    NumberRange,
    Optional,
    ValidationError,
)

from .models import Book, User

# check_deliverability=False => no DNS lookups, so the app also works offline
# (and with demo addresses like admin@elibrary.test).
email = Email(check_deliverability=False)

GENRES = [
    ("", "All genres"),
    ("Fiction", "Fiction"),
    ("Science", "Science"),
    ("Technology", "Technology"),
    ("Computer Science", "Computer Science"),
    ("Mathematics", "Mathematics"),
    ("History", "History"),
    ("Biography", "Biography"),
    ("Commerce", "Commerce"),
    ("Reference", "Reference"),
    ("Competitive Exam", "Competitive Exam"),
]


class LoginForm(FlaskForm):
    email = StringField("Email", validators=[DataRequired(), email])
    password = PasswordField("Password", validators=[DataRequired()])
    remember = BooleanField("Remember me")
    submit = SubmitField("Log in")


class RegisterForm(FlaskForm):
    name = StringField("Full name", validators=[DataRequired(), Length(2, 120)])
    email = StringField("Email", validators=[DataRequired(), email])
    phone = StringField("Phone", validators=[Optional(), Length(max=20)])
    password = PasswordField(
        "Password", validators=[DataRequired(), Length(6, 128)]
    )
    confirm = PasswordField(
        "Confirm password", validators=[DataRequired(), EqualTo("password")]
    )
    submit = SubmitField("Create account")

    def validate_email(self, field):
        if User.query.filter_by(email=field.data.lower().strip()).first():
            raise ValidationError("That email is already registered.")


class BookForm(FlaskForm):
    isbn = StringField("ISBN", validators=[DataRequired(), Length(3, 20)])
    title = StringField("Title", validators=[DataRequired(), Length(2, 255)])
    author = StringField("Author", validators=[DataRequired(), Length(2, 120)])
    publisher = StringField("Publisher", validators=[Optional(), Length(max=120)])
    genre = SelectField("Genre", choices=GENRES[1:], validators=[DataRequired()])
    language = StringField("Language", validators=[Optional()], default="English")
    year = IntegerField("Year", validators=[Optional(), NumberRange(1000, 2100)])
    pages = IntegerField("Pages", validators=[Optional(), NumberRange(1, 20000)])
    description = TextAreaField("Description", validators=[Optional(), Length(max=5000)])
    # Named extra_copies (not "copies") so FlaskForm(obj=book) doesn't try to
    # stuff Book.copies (a relationship) into this integer field.
    extra_copies = IntegerField(
        "Copies to add",
        validators=[DataRequired(), NumberRange(1, 50)],
        default=1,
    )
    submit = SubmitField("Save book")

    def validate_isbn(self, field):
        book = Book.query.filter_by(isbn=field.data.strip()).first()
        if book and book.id != getattr(self, "_book_id", None):
            raise ValidationError("A book with this ISBN already exists.")


class IssueForm(FlaskForm):
    """Issue a copy to a member (used by staff)."""

    member_email = StringField(
        "Member email", validators=[DataRequired(), email]
    )
    barcode = StringField("Copy barcode", validators=[DataRequired()])
    due_days = IntegerField(
        "Loan period (days)",
        validators=[DataRequired(), NumberRange(1, 120)],
        default=14,
    )
    submit = SubmitField("Issue book")


class MemberSearchForm(FlaskForm):
    q = StringField("Search members", validators=[Optional()])
    submit = SubmitField("Search")


class SettingsForm(FlaskForm):
    """Editable library rules (admin)."""

    fine_per_day = IntegerField(
        "Fine per day (₹)", validators=[DataRequired(), NumberRange(0, 500)]
    )
    loan_period_days = IntegerField(
        "Loan period (days)", validators=[DataRequired(), NumberRange(1, 120)]
    )
    max_loans = IntegerField(
        "Max loans per member", validators=[DataRequired(), NumberRange(1, 20)]
    )
    submit = SubmitField("Update settings")


class ReviewForm(FlaskForm):
    """Member rating + comment for a book."""

    rating = SelectField(
        "Your rating",
        choices=[
            ("5", "★★★★★  Excellent"),
            ("4", "★★★★  Very good"),
            ("3", "★★★  Good"),
            ("2", "★★  Fair"),
            ("1", "★  Poor"),
        ],
        validators=[DataRequired()],
        default="5",
    )
    comment = TextAreaField(
        "Review", validators=[Optional(), Length(max=2000)], render_kw={"rows": 3}
    )
    submit = SubmitField("Post review")
