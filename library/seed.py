"""Demo data so the project can be shown immediately.

Run with:  flask --app app seed
"""

from datetime import datetime, timedelta
import hashlib

from .extensions import db
from .models import (
    COPY_AVAILABLE,
    COPY_ISSUED,
    ROLE_ADMIN,
    ROLE_LIBRARIAN,
    ROLE_MEMBER,
    Book,
    Copy,
    Loan,
    Reservation,
    Review,
    User,
)
from .services import issue_copy, place_reservation
from .utils import make_barcode, make_qr

NOW = datetime.utcnow


def _user(name, email, role=ROLE_MEMBER, fine=0.0, password="password123"):
    user = User(
        name=name,
        email=email,
        role=role,
        member_card_no=f"MEM-{User.query.count() + 1:05d}",
        fine_due=fine,
    )
    user.set_password(password)
    db.session.add(user)
    db.session.flush()
    user.card_qr = make_qr(f"ELIBRARY:{user.member_card_no}:{user.email}", prefix="card")
    return user


def _book(isbn, title, author, genre, year, pages, publisher, description, copies=2):
    book = Book(
        isbn=isbn,
        title=title,
        author=author,
        genre=genre,
        year=year,
        pages=pages,
        publisher=publisher,
        description=description,
        cover_hue=int(hashlib.md5(title.encode()).hexdigest()[:8], 16) % 360,
    )
    db.session.add(book)
    db.session.flush()
    for i in range(copies):
        copy = Copy(book=book, barcode=f"{isbn}-{i + 1:02d}")
        db.session.add(copy)
        db.session.flush()
        copy.barcode_image = make_barcode(copy.barcode)
    return book


def seed_data() -> None:
    if User.query.count():
        print("Database already contains data - skipping seed.")
        return

    # --- People ------------------------------------------------------------
    admin = _user("Library Admin", "admin@elibrary.edu", ROLE_ADMIN, password="admin123")
    librarian = _user("R. Sharma", "librarian@elibrary.edu", ROLE_LIBRARIAN, password="library123")

    members = [
        _user("Aarav Patel", "aarav@elibrary.edu"),
        _user("Diya Nair", "diya@elibrary.edu"),
        _user("Rohan Gupta", "rohan@elibrary.edu", fine=45.0),
        _user("Sneha Iyer", "sneha@elibrary.edu"),
        _user("Kabir Singh", "kabir@elibrary.edu"),
        _user("Meera Joshi", "meera@elibrary.edu"),
    ]
    db.session.commit()

    # --- Books -------------------------------------------------------------
    books = [
        _book("9788126551200", "Operating System Concepts", "Silberschatz", "Computer Science", 2018, 1120, "Wiley", "The classic \"Dinosaur\" book on operating systems: processes, memory, file systems and virtualization.", 3),
        _book("9789353162757", "Introduction to Algorithms", "Cormen", "Computer Science", 2013, 1312, "MIT Press", "Comprehensive coverage of sorting, graphs, dynamic programming and complexity analysis.", 2),
        _book("9788120345164", "Database System Concepts", "Silberschatz", "Computer Science", 2019, 1376, "McGraw Hill", "Relational design, SQL, transactions and database internals.", 3),
        _book("9780134685991", "The C Programming Language", "Kernighan & Ritchie", "Technology", 1988, 272, "Pearson", "The definitive reference for C - pointers, memory and the standard library.", 2),
        _book("9789312147143", "Python Crash Course", "Eric Matthes", "Technology", 2019, 544, "No Starch Press", "A hands-on introduction to Python through projects.", 2),
        _book("9788126571451", "Clean Code", "Robert C. Martin", "Technology", 2008, 464, "Pearson", "Writing readable, maintainable software with practical refactoring examples.", 2),
        _book("9789356023176", "Data Structures and Algorithms Using Python", "Necaise", "Computer Science", 2021, 512, "Wiley", "Lists, trees, graphs and hashing explained with Python code.", 2),
        _book("9780070636653", "Computer Networks", "Andrew S. Tanenbaum", "Technology", 2022, 1136, "Pearson", "From physical layers to TCP/IP, routing and network security.", 2),
        _book("9789355518613", "Java: The Complete Reference", "Herbert Schildt", "Technology", 2023, 1280, "McGraw Hill", "The full Java language, collections, concurrency and JVM internals.", 2),
        _book("9789332543829", "Modern Microeconomics", "A. Koutsoyiannis", "Commerce", 2014, 596, "Pan Macmillan", "Demand, production, market structures and welfare economics.", 1),
        _book("9788129145604", "Wings of Fire", "A.P.J. Abdul Kalam", "Biography", 1999, 180, "Universities Press", "The autobiography of India's Missile Man and former President.", 2),
        _book("9789326191966", "India After Gandhi", "Ramachandra Guha", "History", 2017, 928, "Pan Macmillan", "A single-volume history of independent India.", 1),
        _book("9789355437693", "Word Power Made Easy", "Norman Lewis", "Competitive Exam", 2017, 622, "Jaico", "Vocabulary building for exams and interviews.", 3),
        _book("9789356377509", "The Art of Computer Programming, Vol 1", "Donald Knuth", "Computer Science", 2024, 816, "Addison-Wesley", "Fundamental algorithms, structured programming and analysis of algorithms.", 1),
        _book("9780446676458", "A Brief History of Time", "Stephen Hawking", "Science", 1998, 256, "Bantam", "Black holes, the Big Bang and the nature of time for general readers.", 2),
    ]
    db.session.commit()

    # --- Loans: a healthy mix of active, overdue and returned --------------
    def lend(book_index, member, days_ago, due_days, returned_after=None):
        book = books[book_index]
        free = next((c for c in book.copies if c.status == COPY_AVAILABLE), None)
        if free is None:
            return None
        loan = Loan(
            copy=free,
            member=member,
            issued_at=NOW() - timedelta(days=days_ago),
            due_at=NOW() - timedelta(days=days_ago) + timedelta(days=due_days),
        )
        free.status = COPY_ISSUED
        db.session.add(loan)
        db.session.flush()

        if returned_after is not None:
            loan.returned_at = NOW() - timedelta(days=returned_after)
            late = (loan.returned_at - loan.due_at).days
            if late > 0:
                loan.fine_amount = late * 5
                member.fine_due = round(member.fine_due + loan.fine_amount, 2)
            free.status = COPY_AVAILABLE
        db.session.commit()
        return loan

    lend(0, members[0], 16, 14)                      # overdue
    lend(1, members[1], 4, 14)                       # active
    lend(2, members[2], 20, 14)                      # overdue
    lend(3, members[3], 2, 14)                       # active
    lend(5, members[4], 6, 14)                       # active
    lend(4, members[4], 1, 14)                       # active (2nd book)
    lend(10, members[5], 12, 14)                     # active
    lend(6, members[1], 30, 14, returned_after=16)   # returned late
    lend(9, members[3], 25, 14, returned_after=24)   # returned on time
    lend(12, members[5], 40, 14, returned_after=40)  # returned on time
    lend(14, members[2], 9, 14)                      # active

    # --- Reservations ------------------------------------------------------
    # "Clean Code" (index 5) and "Wings of Fire" (index 10) are fully issued,
    # so queue a couple of members up.
    lend(5, members[0], 3, 14)   # second copy of Clean Code -> fully issued
    lend(10, members[1], 2, 14)  # second copy of Wings of Fire -> fully issued

    for book_index, member in ((5, members[2]), (5, members[3]), (10, members[0])):
        place_reservation(member, books[book_index])

    # --- Reader reviews ---------------------------------------------------
    for book_index, member, rating, comment in (
        (0, members[0], 5, "The clearest explanation of virtual memory I've read."),
        (0, members[1], 4, "A dense but essential textbook — great exercises."),
        (4, members[3], 5, "Project-based Python practice, perfect for beginners."),
        (5, members[4], 5, "Changed the way I write functions and tests."),
        (10, members[5], 5, "Inspiring story, hard to put down."),
    ):
        db.session.add(
            Review(book=books[book_index], user=member, rating=rating, comment=comment)
        )

    db.session.commit()
    print("Seeded: 2 staff, 6 members, 15 titles, loans, queues and reviews.")
