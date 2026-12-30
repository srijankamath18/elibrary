# E-Library — Digital Library & Reservation System

**BCA Final Year Project Report**

| | |
|---|---|
| **Project** | E-Library — Digital Library & Reservation System |
| **Domain** | Web Application / Information System |
| **Frontend** | Jinja2, Bootstrap 5, Chart.js |
| **Backend** | Python 3.12, Flask 3 |
| **Database** | SQLite (PostgreSQL-ready via `DATABASE_URL`) |
| **Version** | 1.0 |

---

## 1. Abstract

Libraries in colleges still rely heavily on paper registers or rudimentary
spreadsheets to track books, loans, fines and waiting lists. This makes
searching slow, overdue fines easy to miss, and reservation queues impossible
to manage fairly.

**E-Library** is a web-based Digital Library and Reservation System built with
Flask and SQLAlchemy. It provides a searchable book catalogue with copy-level
barcodes, role-based borrowing (admin, librarian, member), automatic overdue
fine calculation, a FIFO reservation queue that hands a returned copy to the
next eligible member, e-mail reminders, QR membership cards, reader reviews,
Chart.js analytics, CSV exports and a JSON REST API with per-member API tokens.

The system was validated with an automated end-to-end test suite of **47 checks**
covering visitor, member and staff workflows; all checks passed.

---

## 2. Introduction & Objective

### 2.1 Introduction
A modern college library handles thousands of transactions every semester:
cataloguing new titles, maintaining multiple physical copies, issuing books
for a fixed period, collecting late fees, and managing demand for popular
titles where every copy is already issued. Digitising these workflows reduces
manual errors and improves transparency for both students and librarians.

### 2.2 Objectives
1. Provide a fast **catalogue search** by title, author, ISBN, genre, language
   and availability, with pagination and sorting.
2. Track **individual physical copies** (not just titles) using Code128
   barcodes and printable shelf labels.
3. Enforce **library rules** automatically: loan period, borrowing limit,
   renewal limit, fine-per-day and blocking of defaulters.
4. Maintain a **fair reservation queue** with automatic notification and
   short pickup hold when a copy is returned.
5. Send **e-mail reminders** for due-soon and overdue books (with console
   fallback so the system works offline and in demos).
6. Provide **staff dashboards and reports** with visual charts and Excel-ready
   CSV exports.
7. Expose a **JSON REST API** with auto-generated member API tokens so a
   mobile app or external system can consume the catalogue.

---

## 3. Problem Statement & Scope

### 3.1 Problem
Manual library management leads to:

- Long search times and inaccurate stock counts.
- Lost track of due dates → uncollected overdue fines.
- No transparent way to reserve a book that is currently issued.
- No analytics on popular titles, genres or defaulters.

### 3.2 Scope
**In scope:** user registration & roles, catalogue management, barcode & QR
generation, issue/return/renew, fine calculation & collection, reservation
queue, e-mail notifications, reviews, admin dashboard & reports, CSV export,
REST API, Docker deployment.

**Out of scope:** payment gateway integration, full-text e-book hosting,
multi-branch inventory, RFID hardware integration.

### 3.3 Feasibility
| Dimension | Assessment |
|---|---|
| Technical | Flask, SQLAlchemy and SQLite are lightweight, well-documented and need no paid services |
| Economic | Runs on free-tier hardware / Render free plan; no licence cost |
| Operational | Familiar browser UI; QR/barcode codes can be generated on a normal printer |
| Schedule | Modular blueprints and a seeded demo dataset allow incremental delivery |

---

## 4. Technology Stack

| Layer | Technology | Purpose |
|---|---|---|
| Language | Python 3.12 | Application logic |
| Web framework | Flask 3 (app factory + blueprints) | Routing, templates, CLI |
| ORM | Flask-SQLAlchemy | 7 mapped entities, relationships, migrations via `create_all()` |
| Authentication | Flask-Login | Sessions and role-based access |
| Forms / Security | Flask-WTF, WTForms, email-validator | Validation + CSRF protection |
| Templates / UI | Jinja2, Bootstrap 5, Bootstrap Icons | Responsive interface |
| Charts | Chart.js 4 | Dashboards and reports |
| Barcodes / QR | `python-barcode` (Code128), `qrcode[pil]` | Copy shelf labels and member cards |
| Database | SQLite (default), PostgreSQL optional | Persistence |
| Server / Deploy | Flask dev server, Gunicorn, Docker, Render | Local + cloud hosting |

---

## 5. System Analysis

### 5.1 Actors
| Actor | Responsibilities |
|---|---|
| **Guest** | Browse and search catalogue, view book details and reviews, register |
| **Member** | Borrow (at counter), renew, reserve/cancel, view fines, rate/review, digital card + API token |
| **Librarian** | Manage inventory and copies, issue/return, manage reservations and members, collect fines |
| **Admin** | Everything a librarian does, plus reports, CSV exports and reminder broadcasts |

### 5.2 Functional Requirements
- **FR-1:** Search/filter books; show real-time availability per copy.
- **FR-2:** Auto-generate a unique Code128 barcode for every physical copy.
- **FR-3:** Issue a copy only if the member is active, has no unpaid fines and
  is under the loan limit (default 3).
- **FR-4:** Compute fine = `overdue_days × FINE_PER_DAY` on return and add it
  to the member's `fine_due`.
- **FR-5:** Allow a member to join a FIFO queue when all copies are issued;
  on return, assign the free copy to the first eligible member and hold it
  for 2 days.
- **FR-6:** Allow one renewal, denied if the book is overdue or queued.
- **FR-7:** Generate a QR code on each member's digital card.
- **FR-8:** Send e-mails on issue, reservation, pickup-ready, due-soon and
  overdue; fall back to console logging when SMTP is unconfigured.
- **FR-9:** Provide dashboard statistics, charts, reports and CSV exports.
- **FR-10:** Provide read-only JSON catalogue endpoints and token-authenticated
  member profile.

### 5.3 Non-Functional Requirements
- **Security:** Werkzeug PBKDF2 password hashes, CSRF tokens on all forms,
  role checks on staff routes, parameterised SQLAlchemy queries.
- **Reliability:** transactions (`db.session.commit()`) keep copy status and
  loan records consistent; expired holds released automatically.
- **Usability:** Bootstrap responsive layout, flash feedback, printable labels.
- **Maintainability:** business logic isolated in `services.py`; all rules
  configurable via environment variables.

---

## 6. System Design

### 6.1 Architecture

```text
  Browser / Mobile Client
        │  HTTPS
        ▼
  ┌─────────────────────────────────────────────┐
  │  Flask application (create_app factory)     │
  │  ┌───────────┐ ┌───────────┐ ┌────────────┐ │
  │  │ auth.py   │ │ books.py  │ │ loans.py   │ │  Blueprints
  │  ├───────────┤ ├───────────┤ ├────────────┤ │
  │  │ admin.py  │ │  api.py   │ │ services.py│ │  Business logic
  │  └───────────┘ └───────────┘ └─────┬──────┘ │
  │       forms.py · models.py · utils.py        │
  └───────────┬───────────────────┬──────────────┘
              │ ORM               │ SMTP / console / Google Books
              ▼                   ▼
        SQLite / PostgreSQL    Mail server / External API
```

### 6.2 Data Flow Diagram — Level 0 (Context)

```text
   ┌────────┐   queries / reserve / review    ┌──────────────┐
   │ Member │ ──────────────────────────────► │              │
   └────────┘ ◄────────────────────────────── │   E-Library  │
                                              │    System    │
   ┌──────────┐  manage / reports / CSV       │              │
   │  Staff   │ ◄────────────────────────────► └──────┬───────┘
   └──────────┘                                      │
                                       e-mails / API │
                                                     ▼
                                          ┌────────────────────┐
                                          │ SMTP / Client apps │
                                          └────────────────────┘
```

### 6.3 Data Flow Diagram — Level 1 (Issue / Return / Reservation)

```text
 Member ─► [1.0 Search Catalogue] ─► D1 Books ─► [2.0 Issue Book]
                                                    │ reads D2 Copies
                                                    │ checks D3 Users ( fines / limit )
                                                    ▼
                                            D4 Loans (new record)
                                                    │
 Staff  ─► [3.0 Return Book] ◄──────────────────────┘
             │ computes fine (due_at vs returned_at)
             ├─► D3 Users (fine_due += fine)
             ├─► D2 Copies (status = available)
             └─► [4.0 Fulfil Reservation]
                    │ reads D5 Reservations (FIFO)
                    ├─► D2 Copies (status = hold, hold_until)
                    └─► E-mail to next member
```

### 6.4 Entity Relationship Diagram

```text
  ┌──────────────┐         ┌──────────────┐        ┌──────────────┐
  │    User      │ 1────*  │    Loan      │ *────1 │    Copy      │
  │ PK id        │         │ PK id        │        │ PK id        │
  │ name, email  │         │ issued_at    │        │ barcode (UQ) │
  │ role         │         │ due_at       │        │ status       │
  │ fine_due     │         │ returned_at  │        │ hold_until   │
  │ api_token(UQ)│         │ fine_amount  │        │ condition    │
  └──────┬───────┘         └──────────────┘        └──────┬───────┘
         │ 1                                            * │
         │        ┌─────────────────┐                     │ 1
         └───*────│  Reservation    │ *───1 ┌────────────┘
                  │ status, created │       │
                  └─────────────────┘       ▼
                       * ┌──────────────┐  ┌──────────────┐
         ┌───────────────│    Review    │  │    Book      │
         │               │ rating, text │ *│ isbn, title  │
         │ 1             └──────────────┘  │ author, genre│
  ┌──────┴───────┐        *                 └──────────────┘
  │ ActivityLog  │◄───────┘ (audit entries reference users)
  └──────────────┘
```

**Cardinalities:** User 1─* Loan *─1 Copy *─1 Book; User 1─* Reservation *─1
Book; User 1─* Review *─1 Book; Copy 1─* Loan (history).

### 6.5 Database Schema (summary)

| Table | Key columns | Notes |
|---|---|---|
| `users` | id, name, email (UQ), password_hash, role, member_card_no (UQ), card_qr, api_token (UQ), fine_due, fines_paid, is_active | `api_token` auto-generated by model validator when empty |
| `books` | id, isbn (UQ), title, author, publisher, genre, language, year, pages, description, cover_hue | title-level catalogue |
| `copies` | id, book_id (FK), barcode (UQ), barcode_image, status, hold_user_id, hold_until, condition | physical item; `available / issued / hold / lost` |
| `loans` | id, copy_id (FK), user_id (FK), issued_at, due_at, returned_at, renewals, fine_amount, reminder_sent_at | one row per issue |
| `reservations` | id, book_id (FK), user_id (FK), status, created_at, fulfilled_at | `pending / fulfilled / cancelled` |
| `reviews` | id, book_id (FK), user_id (FK), rating, comment | unique `(book_id, user_id)` |
| `activity_logs` | id, user_id (FK), action, detail, created_at | audit trail |

### 6.6 Module Description

| Module / File | Responsibility |
|---|---|
| `config.py` | Env-driven configuration: DB URL, loan period, fine rate, SMTP |
| `library/models.py` | ORM entities, relationships, derived properties (`is_overdue`, `average_rating`) and `api_token` auto-generation |
| `library/services.py` | **Core logic**: `issue_copy`, `return_loan`, `renew_loan`, `place_reservation`, `_fulfil_next_reservation`, `send_email`, `send_due_reminders` |
| `library/utils.py` | `make_barcode` (Code128 PNG) and `make_qr` (PNG) with Windows-safe filenames |
| `library/forms.py` | WTForms + validators (including offline-safe email validation) |
| `blueprints/auth.py` | Registration (creates card QR + API token), login, logout |
| `blueprints/books.py` | Home, catalogue search/filter, book detail, reviews |
| `blueprints/loans.py` | Member dashboard, reservation, cancel, renew, digital card |
| `blueprints/admin.py` | Dashboard, inventory, ISBN lookup, issue/return, members, reports, CSV, reminders |
| `blueprints/api.py` | Versioned JSON API + Bearer token authentication |
| `library/seed.py` | Deterministic demo dataset (2 staff, 6 members, 15 titles, loans, queues, reviews) |

### 6.7 Key Algorithms

**A. Issue Copy**
1. Look up member and copy by e-mail / barcode.
2. Reject if member blocked, `fine_due > 0`, or active loans ≥ `MAX_LOANS_PER_MEMBER`.
3. Reject if copy is issued / lost / on hold for a different member.
4. Close any pending reservation by this member for the same book.
5. Create `Loan` with `due_at = now + LOAN_PERIOD_DAYS`, set copy `issued`, log activity, commit.
6. Send confirmation e-mail.

**B. Return Copy & Queue Handover**
1. Set `returned_at = now`; `fine = max(0, (returned_at − due_at).days) × FINE_PER_DAY`.
2. Add fine to `user.fine_due`; set copy `available`.
3. Call `_fulfil_next_reservation(book)`: for each pending reservation in
   `created_at` order, skip blocked members, assign the free copy with
   `status = hold`, `hold_until = now + 2 days`, mark reservation `fulfilled`
   and send a "ready for pickup" e-mail.
4. If a fine was charged, send an overdue notice.

**C. Auto-generation of `api_token`**
The `User` model declares `api_token` with a `default=_new_api_token` callable
and a `@validates("api_token")` hook. Whenever the value is `None` or an empty
string (on insert or update), `secrets.token_urlsafe(32)` is generated, so no
member can ever hold a blank token. `rotate_api_token()` sets it to `None` to
revoke and replace it.

---

## 7. Screenshots

**Home page** — hero search, live counters, recently added titles:

![Home page](screenshots/01-home.png)

**Catalogue** — multi-criteria search and filter with book cards:

![Catalogue](screenshots/02-catalogue.png)

**Book detail** — copies with barcodes, availability, average rating and reader reviews:

![Book detail](screenshots/03-book-detail.png)

**Member dashboard** — active loans with due/overdue badges, reservation position, fines:

![Member dashboard](screenshots/04-member-dashboard.png)

**Digital membership card** — QR code and personal API token:

![Membership card](screenshots/05-member-card.png)

**Admin dashboard** — KPI cards, Chart.js graphs, overdue list, activity log:

![Admin dashboard](screenshots/06-admin-dashboard.png)

**Issue & Return** — barcode-based counter form and loan table:

![Issue and return](screenshots/07-admin-loans.png)

**Reports** — monthly figures, top borrowed titles, genre pie chart, overdue and fines:

![Reports](screenshots/08-admin-reports.png)

---

## 8. Testing

### 8.1 Automated Smoke Test
`python smoke_test.py` drives HTTP requests against the running app as a
guest, a newly registered member and an administrator, checking status codes,
redirects, JSON payloads and database side effects.

**Result: 47 / 47 checks passed.**

| Area | Representative checks | Result |
|---|---|---|
| Public pages | `/`, `/books`, search, filters, book detail, 404 | Pass |
| Auth | registration, admin login, role-based 403 | Pass |
| Member | dashboard, QR card, reservation queue, review posting | Pass |
| Staff | dashboard, inventory, issue/return, reservations, members, reports | Pass |
| Exports | overdue.csv, inventory.csv, fines.csv | Pass |
| Core workflow | create book → issue → return → next member's copy placed on hold | Pass |
| REST API | `/books`, `/books/<id>`, `/reviews`, `/stats`, token issue, Bearer/X-API-Token, 401 | Pass |
| ISBN lookup | JSON with graceful offline error (502) | Pass |

### 8.2 Manual Test Cases

| ID | Test case | Steps | Expected | Status |
|---|---|---|---|---|
| TC-01 | Search by author | Enter "Silberschatz" in catalogue search | Matching titles shown | Pass |
| TC-02 | Reserve issued book | Open *Clean Code* as member → Join queue | Queue position displayed, e-mail logged | Pass |
| TC-03 | Overdue fine | Return a loan past `due_at` | Fine added to `fine_due` and shown on dashboard | Pass |
| TC-04 | Borrow with fine | Try to issue to a member with `fine_due > 0` | Denied with clear message | Pass |
| TC-05 | Queue handover | Return the only copy of a queued title | Oldest eligible member's reservation becomes *fulfilled*, copy is *On hold* | Pass |
| TC-06 | Renew with queue | Renew a title with pending reservations | Denied | Pass |
| TC-07 | Barcode/QR | Open shelf label and digital member card | Code128 barcode and QR image render | Pass |
| TC-08 | CSV export | Download overdue CSV | Opens in Excel with UTF-8 BOM | Pass |
| TC-09 | Access control | Visit `/admin/` as member | HTTP 403 | Pass |
| TC-10 | API token | POST `/api/v1/auth/token` → GET `/members/me` with Bearer header | JSON profile returned | Pass |

---

## 9. Security Considerations

- Passwords stored as PBKDF2 hashes via `werkzeug.security`.
- CSRF tokens on all state-changing HTML forms (`Flask-WTF`); JSON API exempt
  and authenticated with Bearer tokens instead.
- Role checks (`@login_required`, `@staff_required`) protect every admin route.
- All queries use SQLAlchemy parameter binding — no raw string SQL.
- Login/session cookies are HttpOnly and signed with `SECRET_KEY`.
- Members with blocked status or unpaid fines cannot borrow; tokens of
  blocked users are rejected by the API.

---

## 10. Conclusion & Future Scope

E-Library successfully digitises the core workflows of a college library:
cataloguing, searching, issuing, returning, fine management, reservation
queues, notifications and reporting. Separating business rules into
`services.py` keeps the application easy to maintain and explain, while seeded
demo data and an automated 47-check test suite make it straightforward to
demonstrate and verify.

Possible enhancements:
1. Online fine payment using Razorpay / Stripe test mode.
2. ISBN auto-fill backed by a local cache, plus cover-image download.
3. Mobile app (Flutter / React Native) consuming the REST API.
4. Push notifications / SMS alongside e-mail reminders.
5. Multi-branch inventory and RFID/self-check-in kiosk support.
6. Deployment with PostgreSQL, Redis task queue for scheduled reminders and
   Gunicorn behind Nginx.

---

## 11. References

1. Flask Documentation — https://flask.palletsprojects.com/
2. Flask-SQLAlchemy Documentation — https://flask-sqlalchemy.palletsprojects.com/
3. Flask-Login Documentation — https://flask-login.readthedocs.io/
4. WTForms / Flask-WTF — https://flask-wtf.readthedocs.io/
5. Bootstrap 5 — https://getbootstrap.com/
6. Chart.js — https://www.chartjs.org/
7. Google Books API — https://developers.google.com/books
