import datetime as dt
import uuid
from dataclasses import dataclass, field

from psycopg import OperationalError, sql
from psycopg.errors import UniqueViolation
from psycopg.types.json import Jsonb
from psycopg_pool import PoolTimeout

from .db import connect
from .schemas import UserProfile
from .slots import describe

MAX_TURNS = 20
REMEMBERED_FOR = dt.timedelta(days=90)


class NameTaken(Exception):
    pass


class NotYours(Exception):
    pass


class NoSuchViewing(Exception):
    pass


class AlreadyDecided(Exception):
    pass


class SlotTaken(Exception):
    pass


@dataclass
class Session:
    session_id: str
    user_id: str
    history: list = field(default_factory=list)
    last_results: list = field(default_factory=list)
    pending: dict = None
    degraded: bool = False

    def add(self, role, content):
        self.history = [*self.history, {"role": role, "content": content}][-MAX_TURNS:]


def _ensure_user(conn, user_id):
    conn.execute("INSERT INTO users (user_id) VALUES (%s) ON CONFLICT DO NOTHING", (user_id,))


def create_account(name, passcode_hash):
    user_id = f"user-{uuid.uuid4()}"
    try:
        with connect() as conn:
            conn.execute("INSERT INTO users (user_id, name) VALUES (%s, %s)", (user_id, name))
            conn.execute(
                "INSERT INTO accounts (name_key, user_id, passcode_hash) VALUES (%s, %s, %s)",
                (name.casefold(), user_id, passcode_hash),
            )
    except UniqueViolation as exc:
        raise NameTaken(name) from exc
    return user_id


def find_account(name):
    with connect() as conn:
        row = conn.execute(
            "SELECT user_id, passcode_hash FROM accounts WHERE name_key = %s", (name.casefold(),)
        ).fetchone()
    return (row["user_id"], row["passcode_hash"]) if row else (None, None)


def load_session(session_id, user_id):
    with connect() as conn:
        _ensure_user(conn, user_id)
        conn.execute(
            "INSERT INTO sessions (session_id, user_id) VALUES (%s, %s) ON CONFLICT DO NOTHING",
            (session_id, user_id),
        )
        row = conn.execute("SELECT user_id, state FROM sessions WHERE session_id = %s", (session_id,)).fetchone()
    if row["user_id"] != user_id:
        raise NotYours(session_id)
    return Session(session_id, user_id, **row["state"])


def save_session(session):
    state = {"history": session.history, "last_results": session.last_results, "pending": session.pending}
    with connect() as conn:
        conn.execute(
            "UPDATE sessions SET state = %s, updated_at = now() WHERE session_id = %s AND user_id = %s",
            (Jsonb(state), session.session_id, session.user_id),
        )


def update_user(user_id, name=None, budget_aed=None):
    with connect() as conn:
        conn.execute(
            "INSERT INTO users (user_id, name, budget_aed, budget_at) "
            "VALUES (%(user)s, %(name)s, %(budget)s, CASE WHEN %(budget)s::int IS NOT NULL THEN now() END) "
            "ON CONFLICT (user_id) DO UPDATE SET name = COALESCE(excluded.name, users.name), "
            "budget_aed = COALESCE(excluded.budget_aed, users.budget_aed), "
            "budget_at = COALESCE(excluded.budget_at, users.budget_at)",
            {"user": user_id, "name": name, "budget": budget_aed},
        )


def add_preference(user_id, preference):
    with connect() as conn:
        _ensure_user(conn, user_id)
        conn.execute(
            "INSERT INTO preferences (user_id, preference) VALUES (%s, %s) "
            "ON CONFLICT (user_id, preference) DO UPDATE SET last_said_at = now()",
            (user_id, preference),
        )


def forget(user_id):
    with connect() as conn:
        conn.execute("UPDATE users SET name = NULL, budget_aed = NULL, budget_at = NULL WHERE user_id = %s", (user_id,))
        conn.execute("UPDATE bookings SET budget_aed = NULL, requirements = NULL WHERE user_id = %s", (user_id,))
        for table in ("preferences", "liked_listings", "sessions"):
            conn.execute(sql.SQL("DELETE FROM {} WHERE user_id = %s").format(sql.Identifier(table)), (user_id,))


def delete_user(user_id):
    with connect() as conn:
        conn.execute("DELETE FROM users WHERE user_id = %s", (user_id,))


def add_liked(user_id, listing_id):
    with connect() as conn:
        _ensure_user(conn, user_id)
        conn.execute(
            "INSERT INTO liked_listings (user_id, listing_id) VALUES (%s, %s) ON CONFLICT DO NOTHING",
            (user_id, listing_id),
        )


def create_booking(user_id, listing_id, starts_at, budget_aed=None, requirements=None, instead_of=None):
    try:
        with connect() as conn:
            _ensure_user(conn, user_id)
            if instead_of:
                conn.execute(
                    "UPDATE bookings SET cancelled_at = now() WHERE id = %s AND user_id = %s", (instead_of, user_id)
                )
            row = conn.execute(
                "INSERT INTO bookings (user_id, listing_id, starts_at, budget_aed, requirements) "
                "VALUES (%s, %s, %s, %s, %s) RETURNING id",
                (user_id, listing_id, starts_at, budget_aed, requirements),
            ).fetchone()
    except UniqueViolation as exc:
        if exc.diag.constraint_name == "one_viewing_per_user_and_slot":
            raise SlotTaken(f"You already have a viewing on {describe(starts_at)}.") from exc
        raise SlotTaken(f"Someone else is viewing that car on {describe(starts_at)}.") from exc
    return row["id"]


def list_bookings(user_id):
    with connect() as conn:
        return conn.execute(
            "SELECT id, listing_id, starts_at, decision FROM bookings "
            "WHERE user_id = %s AND cancelled_at IS NULL AND starts_at > now() ORDER BY starts_at",
            (user_id,),
        ).fetchall()


def cancel_booking(user_id, booking_id):
    with connect() as conn:
        done = conn.execute(
            "UPDATE bookings SET cancelled_at = now() WHERE id = %s AND user_id = %s AND cancelled_at IS NULL",
            (booking_id, user_id),
        )
        return done.rowcount == 1


def viewings_to_decide():
    with connect() as conn:
        return conn.execute(
            "SELECT b.id, b.listing_id, b.starts_at, b.budget_aed, b.requirements, u.name "
            "FROM bookings b JOIN users u USING (user_id) "
            "WHERE b.decision IS NULL AND b.cancelled_at IS NULL AND b.starts_at > now() ORDER BY b.starts_at, b.id"
        ).fetchall()


def decide(booking_id, decision, reason=None):
    with connect() as conn:
        row = conn.execute(
            "UPDATE bookings SET decision = %(decision)s, reason = %(reason)s, decided_at = now(), "
            "cancelled_at = CASE WHEN %(decision)s = 'declined' THEN now() END "
            "WHERE id = %(id)s AND decision IS NULL AND cancelled_at IS NULL RETURNING decision",
            {"id": booking_id, "decision": decision, "reason": reason},
        ).fetchone()
        if row is None:
            row = conn.execute("SELECT decision, cancelled_at FROM bookings WHERE id = %s", (booking_id,)).fetchone()
    if row is None:
        raise NoSuchViewing(booking_id)
    if row["decision"] != decision:
        raise AlreadyDecided(row["decision"] or "cancelled")


def decisions_to_tell(user_id):
    with connect() as conn:
        return conn.execute(
            "SELECT id, listing_id, starts_at, decision, reason FROM bookings "
            "WHERE user_id = %s AND decision IS NOT NULL AND customer_told_at IS NULL ORDER BY decided_at",
            (user_id,),
        ).fetchall()


def mark_told(booking_ids):
    with connect() as conn:
        conn.execute("UPDATE bookings SET customer_told_at = now() WHERE id = ANY(%s)", (booking_ids,))


def reachable():
    try:
        with connect() as conn:
            return conn.execute("SELECT 1").rowcount == 1
    except (PoolTimeout, OperationalError):
        return False


def record_turn(session_id, summary):
    columns = [sql.Identifier(name) for name in ("session_id", *summary)]
    query = sql.SQL("INSERT INTO turns ({}) VALUES ({}) RETURNING id").format(
        sql.SQL(", ").join(columns), sql.SQL(", ").join(sql.Placeholder() * len(columns))
    )
    with connect() as conn:
        if not conn.execute("SELECT FROM sessions WHERE session_id = %s FOR SHARE", (session_id,)).rowcount:
            return None
        return conn.execute(query, (session_id, *summary.values())).fetchone()["id"]


def rate_turn(user_id, turn_id, helpful):
    with connect() as conn:
        done = conn.execute(
            "UPDATE turns SET helpful = %s FROM sessions s "
            "WHERE turns.id = %s AND s.session_id = turns.session_id AND s.user_id = %s", (helpful, turn_id, user_id),
        )
        return done.rowcount == 1


def all_bookings():
    with connect() as conn:
        yield from conn.execute(
            "SELECT b.user_id, u.name, b.listing_id, b.budget_aed, b.requirements, b.starts_at, b.created_at "
            "FROM bookings b JOIN users u USING (user_id) WHERE b.cancelled_at IS NULL ORDER BY b.created_at"
        )


def get_profile(user_id):
    with connect() as conn:
        user = conn.execute(
            "SELECT name, created_at, CASE WHEN budget_at > now() - %s THEN budget_aed END AS budget_aed "
            "FROM users WHERE user_id = %s", (REMEMBERED_FOR, user_id),
        ).fetchone()
        if user is None:
            return UserProfile()
        prefs = conn.execute(
            "SELECT preference FROM preferences WHERE user_id = %s AND last_said_at > now() - %s "
            "ORDER BY last_said_at", (user_id, REMEMBERED_FOR),
        ).fetchall()
        liked = conn.execute(
            "SELECT listing_id FROM liked_listings WHERE user_id = %s ORDER BY created_at", (user_id,)
        ).fetchall()
    return UserProfile(
        name=user["name"],
        budget_aed=user["budget_aed"],
        member_since=user["created_at"].isoformat(),
        preferences=[r["preference"] for r in prefs],
        liked_listings=[r["listing_id"] for r in liked],
        viewings=[f"{describe(r['starts_at'])} (listing {r['listing_id']})" for r in list_bookings(user_id)],
    )
