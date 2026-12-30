"""Authentication routes: register, login, logout."""

from flask import Blueprint, flash, redirect, render_template, request, url_for
from flask_login import current_user, login_required, login_user, logout_user

from ..extensions import db
from ..models import ROLE_MEMBER, ActivityLog, User
from ..utils import make_qr
from ..forms import LoginForm, RegisterForm

auth = Blueprint("auth", __name__, url_prefix="/auth")


@auth.route("/login", methods=["GET", "POST"])
def login():
    if current_user.is_authenticated:
        return redirect(url_for("books.index"))

    form = LoginForm()
    if form.validate_on_submit():
        user = User.query.filter_by(email=form.email.data.lower().strip()).first()
        if user is None or not user.check_password(form.password.data):
            flash("Invalid email or password.", "danger")
        elif not user.is_active:
            flash("Your membership has been blocked. Contact the library.", "danger")
        else:
            login_user(user, remember=form.remember.data)
            ActivityLog.record("login", f"{user.email} logged in", user)
            db.session.commit()
            next_page = request.args.get("next")
            flash(f"Welcome back, {user.name}!", "success")
            return redirect(next_page or url_for("books.index"))

    return render_template("auth/login.html", form=form)


@auth.route("/register", methods=["GET", "POST"])
def register():
    if current_user.is_authenticated:
        return redirect(url_for("books.index"))

    form = RegisterForm()
    if form.validate_on_submit():
        count = User.query.count()
        card_no = f"MEM-{count + 1:05d}"
        user = User(
            name=form.name.data.strip(),
            email=form.email.data.lower().strip(),
            phone=(form.phone.data or "").strip() or None,
            role=ROLE_MEMBER,
            member_card_no=card_no,
        )
        user.set_password(form.password.data)
        db.session.add(user)
        db.session.commit()

        # Generate the QR code printed on the membership card.
        user.card_qr = make_qr(f"ELIBRARY:{user.member_card_no}:{user.email}", prefix="card")
        ActivityLog.record("register", f"{user.name} joined as {card_no}", user)
        db.session.commit()

        login_user(user)
        flash(f"Account created. Your member card number is {card_no}.", "success")
        return redirect(url_for("books.index"))

    return render_template("auth/register.html", form=form)


@auth.route("/logout")
@login_required
def logout():
    logout_user()
    flash("You have been logged out.", "info")
    return redirect(url_for("books.index"))
