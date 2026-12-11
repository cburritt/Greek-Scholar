# removing a user and everything that belongs to them, shared by member delete, reject and house delete

from sqlalchemy import delete, or_, update
from sqlmodel import Session, select

from models import (
    AuditLog,
    ClassGrade,
    Course,
    FlagMute,
    Note,
    RosterEntry,
    Screenshot,
    Submission,
    User,
)


def delete_user_rows(session: Session, user: User) -> list[str]:
    # deletes the user and their data in the session, returns their image files to remove after the commit
    course_ids = list(session.exec(select(Course.id).where(Course.user_id == user.id)).all())
    sub_ids = list(session.exec(select(Submission.id).where(Submission.user_id == user.id)).all())
    image_files = list(session.exec(select(Screenshot.file_name).where(Screenshot.submission_id.in_(sub_ids))).all())

    # log rows about them go, rows where they acted on someone else stay with no name
    session.execute(
        delete(AuditLog).where(
            or_(
                AuditLog.target_user_id == user.id,
                AuditLog.course_id.in_(course_ids),
            )
        )
    )
    session.execute(update(AuditLog).where(AuditLog.actor_id == user.id).values(actor_id=None))

    # a former chair may have written notes, muted flags or corrected grades for others
    session.execute(update(Note).where(Note.author_id == user.id).values(author_id=None))
    session.execute(update(FlagMute).where(FlagMute.muted_by == user.id).values(muted_by=None))
    session.execute(update(ClassGrade).where(ClassGrade.corrected_by == user.id).values(corrected_by=None))
    session.execute(update(RosterEntry).where(RosterEntry.user_id == user.id).values(user_id=None))

    # children first so foreign keys are never left pointing at nothing
    session.execute(delete(FlagMute).where(FlagMute.user_id == user.id))
    session.execute(delete(Note).where(Note.user_id == user.id))
    session.execute(delete(ClassGrade).where(ClassGrade.submission_id.in_(sub_ids)))
    session.execute(delete(Screenshot).where(Screenshot.submission_id.in_(sub_ids)))
    session.execute(delete(Submission).where(Submission.user_id == user.id))
    session.execute(delete(Course).where(Course.user_id == user.id))
    session.delete(user)
    return image_files
