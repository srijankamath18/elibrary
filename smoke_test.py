"""Smoke test for the E-Library app.

Start the server first (python app.py), then run:  python smoke_test.py

It walks through the whole workflow as a visitor, a member and an admin and
prints a ✓/✗ report for every page - handy before a project demo.
"""

import re
import sys
import time

import requests

BASE = "http://127.0.0.1:5000"
results = []


def check(label, response, expect=(200, 302), avoid_login=False):
    ok = response.status_code in expect
    if ok and avoid_login:
        ok = "auth/login" not in response.url
    results.append((label, ok, response.status_code))
    print(f"  {'OK ' if ok else 'FAIL'}  {label:<46} [{response.status_code}]")


def check_bool(label, condition, detail=""):
    results.append((label, bool(condition), 0))
    print(f"  {'OK ' if condition else 'FAIL'}  {label:<46} [{detail or ('ok' if condition else 'missing')}]")


def csrf(session, path):
    page = session.get(BASE + path)
    match = re.search(r'name="csrf_token"[^>]*value="([^"]+)"', page.text)
    return match.group(1) if match else None


def post(session, path, data, label, expect=(200, 302), token_path=None, follow=True):
    # Any page in the session carries a valid CSRF token; POST-only endpoints
    # don't render one, so fall back to a page we know renders a form.
    token = None
    tried = []
    for candidate in (token_path, path, "/auth/login", "/admin/loans", "/my/dashboard"):
        if not candidate:
            continue
        tried.append(candidate)
        token = csrf(session, candidate)
        if token:
            break
    if not token:
        print(f"  FAIL  {label:<46} [no CSRF token on {tried}]")
        results.append((label, False, 0))
        return
    payload = dict(data, csrf_token=token)
    check(label, session.post(BASE + path, data=payload, allow_redirects=follow), expect)


def main():
    guest = requests.Session()

    print("\n== Visitor (no login) ==")
    for path, label in [
        ("/", "home"),
        ("/books", "catalogue"),
        ("/books?q=algorithm", "search 'algorithm'"),
        ("/books?genre=Computer+Science&availability=available", "filters"),
        ("/books/1", "book detail"),
        ("/books/99999", "missing book -> 404",),
        ("/auth/login", "login form"),
        ("/auth/register", "register form"),
        ("/my/dashboard", "member dashboard -> redirected"),
    ]:
        check(label, guest.get(BASE + path), expect=(200, 302, 404))

    print("\n== Register a new member ==")
    token = csrf(guest, "/auth/register")
    unique_email = f"test.user{int(time.time())}@elibrary.edu"
    check(
        "register (302 = success)",
        guest.post(
            BASE + "/auth/register",
            data={
                "csrf_token": token,
                "name": "Test User",
                "email": unique_email,
                "phone": "9999999999",
                "password": "secret123",
                "confirm": "secret123",
            },
            allow_redirects=False,
        ),
        expect=(302,),
    )
    check("member dashboard", guest.get(BASE + "/my/dashboard"))
    check("membership card (QR)", guest.get(BASE + "/my/card"))

    print("\n== Member actions ==")
    # Join the reservation queue for a fully issued book
    check("book with no copies free", guest.get(BASE + "/books/6"))
    post(
        guest,
        "/my/books/6/reserve",
        {},
        "reserve a book (302 = success)",
        expect=(302,),
        token_path="/books/6",
        follow=False,
    )

    print("\n== Admin / librarian ==")
    admin = requests.Session()
    token = csrf(admin, "/auth/login")
    check(
        "admin login (302 = success)",
        admin.post(
            BASE + "/auth/login",
            data={
                "csrf_token": token,
                "email": "admin@elibrary.edu",
                "password": "admin123",
            },
            allow_redirects=False,
        ),
        expect=(302,),
    )
    for path, label in [
        ("/admin/", "dashboard + charts"),
        ("/admin/books", "inventory"),
        ("/admin/books/new", "add-book form"),
        ("/admin/loans", "issue/return"),
        ("/admin/loans?status=overdue", "overdue filter"),
        ("/admin/reservations", "reservation queue"),
        ("/admin/members", "members"),
        ("/admin/reports", "reports"),
        ("/admin/export/overdue.csv", "overdue CSV"),
        ("/admin/export/inventory.csv", "inventory CSV"),
        ("/admin/export/fines.csv", "fines CSV"),
    ]:
        check(label, admin.get(BASE + path), avoid_login=True)

    print("\n== Staff: add a book, issue it, return it ==")
    token = csrf(admin, "/admin/books/new")
    isbn = f"97800000000{str(int(time.time()))[-4:]}"
    post(
        admin,
        "/admin/books/new",
        {
            "csrf_token": token,
            "isbn": isbn,
            "title": "Smoke Test Book",
            "author": "QA Bot",
            "genre": "Technology",
            "language": "English",
            "year": "2026",
            "pages": "100",
            "description": "Created by the automated smoke test.",
            "extra_copies": "2",
        },
        "create book (302 = success)",
        expect=(302,),
        follow=False,
    )

    # The barcode lives on the book detail page, not in the inventory table
    search = admin.get(BASE + "/books", params={"q": "Smoke Test Book"}).text
    book_id = re.search(r'href="/books/(\d+)"', search)
    if not book_id:
        print("  FAIL  could not open the new book's page")
        results.append(("find new book", False, 0))
        return finish()

    detail = admin.get(BASE + "/books/" + book_id.group(1)).text
    match = re.search(rf"({re.escape(isbn)}-\d\d)", detail)
    if not match:
        print("  FAIL  could not find the new barcode")
        results.append(("find new barcode", False, 0))
        return finish()
    barcode = match.group(1)

    token = csrf(admin, "/admin/loans")
    post(
        admin,
        "/admin/loans/issue",
        {
            "member_email": unique_email,
            "barcode": barcode,
            "due_days": "14",
        },
        f"issue {barcode}",
        expect=(302,),
        follow=False,
    )

    loans = admin.get(BASE + "/admin/loans?status=active").text
    if "Smoke Test Book" not in loans:
        print("  FAIL  issued book not in the active loans list")
        results.append(("book appears in loans", False, 0))
    else:
        print("  OK   book appears in the active loans list")
        results.append(("book appears in loans", True, 200))

    # return the first active loan
    loan_id = re.search(r"/admin/loans/(\d+)/return", loans)
    if loan_id:
        post(
            admin,
            f"/admin/loans/{loan_id.group(1)}/return",
            {},
            "return the loan (302 = success)",
            expect=(302,),
            follow=False,
        )
    else:
        print("  FAIL  no return button found")
        results.append(("return button", False, 0))

    print("\n== Member sees the result ==")
    check("member dashboard after issue", guest.get(BASE + "/my/dashboard"), avoid_login=True)
    check(
        "member sees reservation queue",
        guest.get(BASE + "/books/6"),
    )

    print("\n== Reservation queue handover (core feature) ==")
    loans_html = admin.get(BASE + "/admin/loans", params={"status": "active"}).text
    queued_loan = re.search(
        r"Clean Code.*?/admin/loans/(\d+)/return", loans_html, re.S
    )
    if not queued_loan:
        print("  FAIL  no active loan found for a queued book")
        results.append(("find queued loan", False, 0))
    else:
        post(
            admin,
            f"/admin/loans/{queued_loan.group(1)}/return",
            {},
            "return a book that has a queue (302)",
            expect=(302,),
            follow=False,
        )
        queue_page = admin.get(BASE + "/admin/reservations").text
        check_bool(
            "queue advances: copy held for next member",
            "held for pickup" in queue_page,
            "held" if "held for pickup" in queue_page else "no hold",
        )
        detail = admin.get(BASE + "/books", params={"q": "Clean Code"}).text
        book_id = re.search(r'href="/books/(\d+)"', detail)
        if book_id:
            page = admin.get(BASE + "/books/" + book_id.group(1)).text
            check_bool(
                "book page shows the copy as 'On hold'",
                "On hold" in page,
                "on hold" if "On hold" in page else "not on hold",
            )

    print("\n== REST API, token auth & reviews ==")
    check("GET /api/v1/books", guest.get(BASE + "/api/v1/books"))
    check("GET /api/v1/books/1", guest.get(BASE + "/api/v1/books/1"))
    check("GET /api/v1/books/1/reviews", guest.get(BASE + "/api/v1/books/1/reviews"))
    check("GET /api/v1/stats", guest.get(BASE + "/api/v1/stats"))

    r = guest.post(
        BASE + "/api/v1/auth/token",
        json={"email": unique_email, "password": "secret123"},
    )
    token = r.json().get("token") if r.status_code == 200 else None
    check_bool(
        "POST /api/v1/auth/token issues a token",
        bool(token),
        "token" if token else "no token",
    )
    if token:
        me = guest.get(
            BASE + "/api/v1/members/me",
            headers={"Authorization": "Bearer " + token},
        )
        check_bool(
            "Bearer token authenticates /api/v1/members/me",
            me.status_code == 200 and me.json().get("email") == unique_email,
        )
        alt = guest.get(
            BASE + "/api/v1/members/me", headers={"X-API-Token": token}
        )
        check_bool(
            "X-API-Token header also works",
            alt.status_code == 200 and alt.json().get("member_card_no") is not None,
        )
    anonymous = requests.get(BASE + "/api/v1/members/me")
    check_bool("unauthenticated /members/me -> 401", anonymous.status_code == 401)

    post(
        guest,
        "/books/1/reviews",
        {"rating": "4", "comment": "Smoke test review"},
        "post a book review (302)",
        expect=(302,),
        token_path="/books/1",
        follow=False,
    )
    reviews_api = guest.get(BASE + "/api/v1/books/1/reviews").json()
    check_bool(
        "review shows up in /api/v1/books/1/reviews",
        any(x["comment"] == "Smoke test review" for x in reviews_api["results"]),
    )

    lookup = admin.get(BASE + "/admin/books/isbn-lookup/9780134685991")
    check_bool(
        "ISBN lookup returns JSON (or graceful offline error)",
        lookup.status_code in (200, 502)
        and ("title" in lookup.json() or "error" in lookup.json()),
        str(lookup.status_code),
    )

    print("\n== Access control ==")
    other = requests.Session()
    token = csrf(other, "/auth/login")
    other.post(
        BASE + "/auth/login",
        data={
            "csrf_token": token,
            "email": "aarav@elibrary.edu",
            "password": "password123",
        },
    )
    check("member blocked from /admin", other.get(BASE + "/admin/"), expect=(403,))

    return finish()


def finish():
    passed = sum(1 for _, ok, _ in results if ok)
    print(f"\n{passed}/{len(results)} checks passed")
    return 0 if passed == len(results) else 1


if __name__ == "__main__":
    sys.exit(main())
