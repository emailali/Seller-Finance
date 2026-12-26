"""Commands for the people who run the service. There is no address on the internet that does the same.

    python -m app.admin create-organization --name "Example Trading" --owner-email owner@example.com

It uses the same settings and the same restricted database role as the API.
"""

import argparse
import sys
from collections.abc import Callable, Sequence
from typing import Annotated
from uuid import UUID

import psycopg
from psycopg_pool import PoolTimeout
from pydantic import AfterValidator, Field, ValidationError

from app.audit import record
from app.auth import Email
from app.database import Database, set_context
from app.errors import AppError, describe_problems
from app.identity import Identity, IdentityProvider, IdentityUnavailable, PasswordLink, build_identity_provider
from app.mail import NotEmailed, build_mail
from app.passwords import send_invitation, send_notice
from app.requests import RequestBody, not_blank, storable
from app.settings import SettingsError, load_settings


class NewOrganization(RequestBody):
    name: Annotated[str, Field(max_length=200), AfterValidator(storable), AfterValidator(not_blank)]
    owner_email: Email


def _checked(name: str, owner_email: str) -> NewOrganization:
    try:
        return NewOrganization(name=name, owner_email=owner_email)
    except ValidationError as error:
        problems = [{**problem, "loc": ("command", *problem["loc"])} for problem in error.errors()]
    raise AppError(describe_problems(problems))


# The email, the user, the link if they need one, and the name of the organization.
Invite = Callable[[str, UUID, PasswordLink | None, str], None]


def create_organization(
    database: Database, provider: IdentityProvider, name: str, owner_email: str, invite: Invite | None = None
) -> UUID:
    """The organization, its first owner and the audit event are saved together or not at all.

    `invite` emails the owner. Someone without an account gets one. Without `invite` the account must exist.
    """
    asked = _checked(name, owner_email)
    try:
        owner = provider.find_user(asked.owner_email)
    except IdentityUnavailable:
        raise AppError("Supabase Auth did not answer. Nothing was created.") from None
    link: PasswordLink | None = None
    if owner is None:
        if invite is None:
            raise AppError("No account has this email. Create the user in Supabase first. Nothing was created.")
        try:
            link = provider.invite(asked.owner_email)
        except IdentityUnavailable:
            raise AppError("Supabase Auth did not create the account. Nothing was created.") from None
        owner = Identity(link.user_id)
    elif owner.pending and invite is not None:
        try:
            link = provider.password_link(asked.owner_email)
        except IdentityUnavailable:
            raise AppError("Supabase Auth did not answer. Nothing was created.") from None
    with database.user_transaction(owner.user_id) as connection:
        same = connection.execute(
            """select from app.organizations as organization
               join app.organization_members as member on member.organization_id = organization.id
               where member.user_id = %s and member.role = 'owner' and member.removed_at is null
                 and lower(organization.name) = lower(%s)""",
            [owner.user_id, asked.name],
        ).fetchone()
        if same is not None:
            raise AppError("This person already owns an organization with this name. Nothing was created.")
        row = connection.execute("select app.create_organization(%s)", [asked.name]).fetchone()
        organization_id: UUID = row[0]  # type: ignore[index]
        set_context(connection, owner.user_id, organization_id)
        # The actor is the owner, because the database accepts no other. `by` says who really did it.
        record(connection, organization_id, owner.user_id, "organization.created", details={"by": "admin_command"})
    if invite:
        invite(asked.owner_email, owner.user_id, link, asked.name)
    return organization_id


def _arguments(argv: Sequence[str] | None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(prog="python -m app.admin", description="Commands for administrators.")
    commands = parser.add_subparsers(dest="command", required=True)
    create = commands.add_parser("create-organization", help="create an organization with its first owner")
    create.add_argument("--name", required=True, help="the name that its members see")
    create.add_argument("--owner-email", required=True, help="gets an invitation if they have no account yet")
    create.add_argument("--yes", action="store_true", help="do not ask for confirmation")
    return parser.parse_args(argv)


def main(argv: Sequence[str] | None = None) -> int:
    arguments = _arguments(argv)
    try:
        settings = load_settings()
        provider = build_identity_provider(settings)
        if provider is None or settings.database_url is None:
            raise AppError("Set DATABASE_URL and a sign-in provider first. See docs/ENVIRONMENT_VARIABLES.md.")
        asked = _checked(arguments.name, arguments.owner_email)
        print(f"Environment:  {settings.app_env}\nOrganization: {asked.name}\nFirst owner:  {asked.owner_email}")
        # An organization cannot be deleted again, so a typing mistake stays.
        if not arguments.yes and input("Create it? Type yes: ").strip().lower() != "yes":
            raise AppError("Stopped. Nothing was created.")
        database = Database(settings.database_url, max_size=1)
        database.open()
        mail = build_mail(settings)

        def invite(email: str, user_id: UUID, link: PasswordLink | None, organization: str) -> None:
            assert mail
            try:
                if link:
                    send_invitation(mail, settings, email, link, organization)
                    print("The owner had no password yet. They got an email to choose one.")
                else:
                    send_notice(mail, settings, email, user_id, organization)
                    print("The owner had an account. They got an email that the workspace is ready.")
            except NotEmailed as failure:
                print(
                    f"The owner got no email: {failure.reason}. Tell them to open the sign-in page. If they have no"
                    ' password, "Forgot your password?" sends them a link.'
                )

        try:
            organization_id = create_organization(
                database, provider, asked.name, asked.owner_email, invite if mail else None
            )
        finally:
            database.close()
            if mail:
                mail.close()
    except (AppError, SettingsError) as error:
        print(error, file=sys.stderr)
        return 1
    except EOFError:
        print("Nobody answered. Add --yes to run without a question. Nothing was created.", file=sys.stderr)
        return 1
    except (psycopg.Error, PoolTimeout) as error:
        print(f"The database refused or did not answer ({type(error).__name__}).", file=sys.stderr)
        return 1
    print(f"Created organization {organization_id}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
