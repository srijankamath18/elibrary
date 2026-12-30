"""Member self-service routes: dashboard, reservations, renewals, card."""

from flask import Blueprint, flash, redirect, render_template, url_for
from flask_login import current_user, login_required

from ..extensions import db
from ..models import Book, Loan, Reservation
from ..services import cancel_reservation, place_reservation, renew_loan

loans = Blueprint("member", __name__, url_prefix="/my")


@loans.route("/dashboard")
@login_required
def dashboard():
    active = current_user.active_loans.order_by(Loan.due_at.asc()).all()
    history = (
        current_user.loans.filter(Loan.returned_at.isnot(None))
        .order_by(Loan.returned_at.desc())
        .limit(10)
        .all()
    )
    reservations = (
        current_user.reservations.order_by(Reservation.created_at.desc()).limit(10).all()
    )
    return render_template(
        "member/dashboard.html",
        active=active,
        history=history,
        reservations=reservations,
    )


@loans.route("/books/<int:book_id>/reserve", methods=["POST"])
@login_required
def reserve(book_id: int):
    book = Book.query.get_or_404(book_id)
    ok, message = place_reservation(current_user, book)
    flash(message, "success" if ok else "warning")
    return redirect(url_for("books.detail", book_id=book_id))


@loans.route("/reservations/<int:reservation_id>/cancel", methods=["POST"])
@login_required
def cancel(reservation_id: int):
    reservation = Reservation.query.get_or_404(reservation_id)
    if reservation.user_id != current_user.id and not current_user.is_staff:
        flash("That is not your reservation.", "danger")
        return redirect(url_for("member.dashboard"))

    ok, message = cancel_reservation(reservation)
    flash(message, "success" if ok else "warning")
    return redirect(url_for("member.dashboard"))


@loans.route("/loans/<int:loan_id>/renew", methods=["POST"])
@login_required
def renew(loan_id: int):
    loan = Loan.query.get_or_404(loan_id)
    if loan.user_id != current_user.id and not current_user.is_staff:
        flash("That is not your loan.", "danger")
        return redirect(url_for("member.dashboard"))

    ok, message = renew_loan(loan)
    flash(message, "success" if ok else "warning")
    return redirect(url_for("member.dashboard"))


@loans.route("/card")
@login_required
def card():
    """Digital membership card with QR code (scan at the counter)."""
    issued = current_user.loans.count()
    return render_template("member/card.html", issued=issued)
