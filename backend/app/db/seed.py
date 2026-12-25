from datetime import date, timedelta
import logging
from typing import Optional
import uuid

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.rbac import PERMISSIONS_CATALOG, ROLE_DEFAULT_PERMISSIONS
from app.core.security import hash_password, utc_now
from app.db.session import AsyncSessionLocal
from app.models.collaboration import (
    Meeting,
    MeetingParticipant,
    PocketItem,
    Poll,
    PollOption,
    RetentionPolicy,
    Story,
)
from app.models.identity import (
    Department,
    EmployeeProfile,
    Permission,
    Role,
    RolePermission,
    Team,
    User,
    UserRole,
)
from app.models.messaging import (
    Channel,
    ChannelMember,
    Conversation,
    ConversationMember,
    Group,
    GroupMember,
    Message,
    PinnedMessage,
)

logger = logging.getLogger(__name__)

ROLE_DEFINITIONS = [
    ("super_admin", "Super Admin", "Complete platform, security, audit, and org control"),
    ("hr_admin", "HR Admin", "Employee profiles, HR announcements, policies, onboarding"),
    ("department_admin", "Department Admin", "Department groups, members, announcements, moderation"),
    ("team_leader", "Team Leader", "Project groups, team discussions, meetings, updates"),
    ("employee", "Employee", "Messaging, calls, meetings, files, stories, polls, Pocket"),
]

DEFAULT_CHANNELS = [
    (
        "company-announcements",
        "Company Announcements",
        "company_announcements",
        "Official Sagittariuz leadership updates and company-wide notices.",
        True,
        True,
    ),
    (
        "hr-announcements",
        "HR Announcements",
        "hr_announcements",
        "People & Culture policies, holidays, benefits, and onboarding updates.",
        True,
        False,
    ),
    (
        "engineering",
        "Engineering",
        "engineering",
        "Architecture discussions, RFCs, deployments, and platform engineering.",
        False,
        False,
    ),
    (
        "marketing",
        "Marketing",
        "marketing",
        "Brand launches, product marketing campaigns, and messaging.",
        False,
        False,
    ),
    (
        "sales",
        "Sales",
        "sales",
        "Enterprise pipeline updates, customer wins, and revenue operations.",
        False,
        False,
    ),
    (
        "projects",
        "Projects",
        "projects",
        "Cross-functional milestone tracking and release coordination.",
        False,
        False,
    ),
    (
        "general",
        "General Discussion",
        "general",
        "Company-wide watercooler, introductions, and daily collaboration.",
        False,
        False,
    ),
    (
        "events",
        "Events & Townhalls",
        "events",
        "All-hands schedules, hackathons, and team celebrations.",
        False,
        False,
    ),
]


async def seed_database(db: Optional[AsyncSession] = None) -> None:
    owns_session = db is None
    session = db or AsyncSessionLocal()
    try:
        # 1. Permissions
        perm_map: dict[str, Permission] = {}
        for code, module, desc in PERMISSIONS_CATALOG:
            existing = (
                await session.execute(select(Permission).where(Permission.code == code))
            ).scalar_one_or_none()
            if existing is None:
                existing = Permission(code=code, module=module, description=desc)
                session.add(existing)
                await session.flush()
            perm_map[code] = existing

        # 2. Roles & RolePermissions
        role_map: dict[str, Role] = {}
        for slug, name, desc in ROLE_DEFINITIONS:
            role_obj = (
                await session.execute(select(Role).where(Role.slug == slug))
            ).scalar_one_or_none()
            if role_obj is None:
                role_obj = Role(slug=slug, name=name, description=desc, is_system=True)
                session.add(role_obj)
                await session.flush()
                for pcode in ROLE_DEFAULT_PERMISSIONS.get(slug, []):
                    if pcode in perm_map:
                        session.add(
                            RolePermission(
                                role_id=role_obj.id, permission_id=perm_map[pcode].id
                            )
                        )
            role_map[slug] = role_obj

        # 3. Retention policies
        for scope, days in [
            ("direct_messages", 730),
            ("group_messages", 730),
            ("channels", 1825),
            ("files", 1095),
            ("audit_logs", 2555),
        ]:
            rp = (
                await session.execute(
                    select(RetentionPolicy).where(RetentionPolicy.scope == scope)
                )
            ).scalar_one_or_none()
            if rp is None:
                session.add(RetentionPolicy(scope=scope, retention_days=days))

        # Check if core seed user already exists
        existing_admin = (
            await session.execute(
                select(User).where(User.email == "arjun.mehta@sagittariuz.com")
            )
        ).scalar_one_or_none()
        if existing_admin is not None:
            await session.commit()
            return

        # 4. Departments & Teams
        dept_defs = [
            ("Executive & Operations", "EXEC", "Executive leadership and corporate operations"),
            ("Human Resources", "HR", "People operations, talent acquisition, and workplace culture"),
            ("Engineering", "ENG", "Core platform, infrastructure, security, and product engineering"),
            ("Product & Design", "PROD", "Product management, UX research, and design systems"),
            ("Sales & Marketing", "GTM", "Enterprise growth, brand marketing, and revenue enablement"),
        ]
        dept_map: dict[str, Department] = {}
        for name, code, desc in dept_defs:
            d = Department(name=name, code=code, description=desc)
            session.add(d)
            await session.flush()
            dept_map[code] = d

        team_platform = Team(
            department_id=dept_map["ENG"].id,
            name="Platform Infrastructure",
            description="Distributed backend, real-time messaging, and security",
        )
        team_frontend = Team(
            department_id=dept_map["ENG"].id,
            name="Frontend Experience",
            description="Web client architecture and design systems",
        )
        team_people = Team(
            department_id=dept_map["HR"].id,
            name="People Operations",
            description="Employee lifecycle, policies, and onboarding",
        )
        session.add_all([team_platform, team_frontend, team_people])
        await session.flush()

        # 5. Seed Employees (Real Argon2id hashed credentials)
        default_pw_hash = hash_password("Sagittariuz@2026!")
        employees_seed = [
            {
                "email": "arjun.mehta@sagittariuz.com",
                "code": "SGZ-001",
                "name": "Arjun Mehta",
                "dept": "EXEC",
                "team": None,
                "designation": "Chief Technology Officer",
                "role": "super_admin",
                "status": "active",
                "office": "Bengaluru HQ",
                "phone": "+91-80-4000-1001",
                "joined": date(2022, 1, 10),
                "manager_email": None,
                "status_text": "Leading Q4 Platform Architecture Review",
            },
            {
                "email": "priya.nair@sagittariuz.com",
                "code": "SGZ-002",
                "name": "Priya Nair",
                "dept": "HR",
                "team": team_people.id,
                "designation": "VP of People & Culture",
                "role": "hr_admin",
                "status": "active",
                "office": "Bengaluru HQ",
                "phone": "+91-80-4000-1002",
                "joined": date(2022, 3, 15),
                "manager_email": "arjun.mehta@sagittariuz.com",
                "status_text": "Annual Benefits & Onboarding Open Hours",
            },
            {
                "email": "vikram.rao@sagittariuz.com",
                "code": "SGZ-003",
                "name": "Vikram Rao",
                "dept": "ENG",
                "team": team_platform.id,
                "designation": "Director of Engineering",
                "role": "department_admin",
                "status": "active",
                "office": "Bengaluru HQ",
                "phone": "+91-80-4000-1003",
                "joined": date(2022, 6, 1),
                "manager_email": "arjun.mehta@sagittariuz.com",
                "status_text": "Reviewing Sprint 28 RFCs",
            },
            {
                "email": "ananya.sharma@sagittariuz.com",
                "code": "SGZ-004",
                "name": "Ananya Sharma",
                "dept": "ENG",
                "team": team_frontend.id,
                "designation": "Staff Frontend Team Lead",
                "role": "team_leader",
                "status": "active",
                "office": "Hyderabad Studio",
                "phone": "+91-40-4000-1004",
                "joined": date(2023, 2, 20),
                "manager_email": "vikram.rao@sagittariuz.com",
                "status_text": "Shipping Design Tokens v4",
            },
            {
                "email": "rohan.kapoor@sagittariuz.com",
                "code": "SGZ-005",
                "name": "Rohan Kapoor",
                "dept": "ENG",
                "team": team_platform.id,
                "designation": "Senior Distributed Systems Engineer",
                "role": "employee",
                "status": "active",
                "office": "Bengaluru HQ",
                "phone": "+91-80-4000-1005",
                "joined": date(2023, 8, 14),
                "manager_email": "vikram.rao@sagittariuz.com",
                "status_text": "Deep focus — WebSocket stream benchmarks",
            },
            {
                "email": "meera.iyer@sagittariuz.com",
                "code": "SGZ-006",
                "name": "Meera Iyer",
                "dept": "PROD",
                "team": None,
                "designation": "Principal Product Designer",
                "role": "employee",
                "status": "active",
                "office": "Mumbai Office",
                "phone": "+91-22-4000-1006",
                "joined": date(2024, 1, 8),
                "manager_email": "ananya.sharma@sagittariuz.com",
                "status_text": "Conducting enterprise usability interviews",
            },
            {
                "email": "kabir.das@sagittariuz.com",
                "code": "SGZ-007",
                "name": "Kabir Das",
                "dept": "GTM",
                "team": None,
                "designation": "Account Executive",
                "role": "employee",
                "status": "deactivated",
                "office": "Remote",
                "phone": "+91-11-4000-1007",
                "joined": date(2023, 5, 1),
                "manager_email": "arjun.mehta@sagittariuz.com",
                "status_text": "Offboarded",
            },
        ]

        user_by_email: dict[str, User] = {}
        for emp in employees_seed:
            u = User(
                email=emp["email"],
                password_hash=default_pw_hash,
                status=emp["status"],
                email_verified=True,
                onboarding_completed=True,
                suspended_at=utc_now() if emp["status"] == "deactivated" else None,
            )
            session.add(u)
            await session.flush()
            user_by_email[emp["email"]] = u

            session.add(
                UserRole(
                    user_id=u.id,
                    role_id=role_map[emp["role"]].id,
                    scope_department_id=(
                        dept_map[emp["dept"]].id
                        if emp["role"] == "department_admin"
                        else None
                    ),
                )
            )

        for emp in employees_seed:
            u = user_by_email[emp["email"]]
            mgr_id = (
                user_by_email[emp["manager_email"]].id
                if emp["manager_email"]
                else None
            )
            session.add(
                EmployeeProfile(
                    user_id=u.id,
                    employee_code=emp["code"],
                    full_name=emp["name"],
                    department_id=dept_map[emp["dept"]].id,
                    team_id=emp["team"],
                    manager_id=mgr_id,
                    designation=emp["designation"],
                    contact_number=emp["phone"],
                    joining_date=emp["joined"],
                    location_office=emp["office"],
                    status_text=emp["status_text"],
                    availability_status=(
                        "offline" if emp["status"] == "deactivated" else "available"
                    ),
                )
            )

        dept_map["EXEC"].manager_id = user_by_email["arjun.mehta@sagittariuz.com"].id
        dept_map["HR"].manager_id = user_by_email["priya.nair@sagittariuz.com"].id
        dept_map["ENG"].manager_id = user_by_email["vikram.rao@sagittariuz.com"].id
        team_platform.leader_id = user_by_email["vikram.rao@sagittariuz.com"].id
        team_frontend.leader_id = user_by_email["ananya.sharma@sagittariuz.com"].id
        team_people.leader_id = user_by_email["priya.nair@sagittariuz.com"].id
        await session.flush()

        active_users = [
            user_by_email[e["email"]]
            for e in employees_seed
            if e["status"] == "active"
        ]
        arjun = user_by_email["arjun.mehta@sagittariuz.com"]
        priya = user_by_email["priya.nair@sagittariuz.com"]
        vikram = user_by_email["vikram.rao@sagittariuz.com"]
        ananya = user_by_email["ananya.sharma@sagittariuz.com"]
        rohan = user_by_email["rohan.kapoor@sagittariuz.com"]
        meera = user_by_email["meera.iyer@sagittariuz.com"]
        now = utc_now()

        # 6. Official Channels across all 8 required categories
        channel_by_slug: dict[str, Channel] = {}
        for slug, name, category, desc, ann_only, company_wide in DEFAULT_CHANNELS:
            conv = Conversation(
                type="channel",
                created_by_id=arjun.id,
                last_message_at=now,
                last_message_preview=f"Welcome to #{slug}",
            )
            session.add(conv)
            await session.flush()
            ch = Channel(
                conversation_id=conv.id,
                created_by_id=arjun.id,
                department_id=(
                    dept_map["HR"].id
                    if category == "hr_announcements"
                    else (dept_map["ENG"].id if category == "engineering" else None)
                ),
                name=name,
                slug=slug,
                category=category,
                description=desc,
                is_private=False,
                is_announcement_only=ann_only,
                is_company_wide=company_wide,
                comments_enabled=True,
            )
            session.add(ch)
            await session.flush()
            channel_by_slug[slug] = ch

            for u in active_users:
                c_role = (
                    "admin"
                    if u.id == arjun.id
                    or (category == "hr_announcements" and u.id == priya.id)
                    or (category == "engineering" and u.id == vikram.id)
                    else "subscriber"
                )
                session.add(
                    ChannelMember(channel_id=ch.id, user_id=u.id, channel_role=c_role)
                )
                session.add(
                    ConversationMember(conversation_id=conv.id, user_id=u.id)
                )

            welcome_msg = Message(
                conversation_id=conv.id,
                sender_id=priya.id if category == "hr_announcements" else arjun.id,
                message_type="announcement" if ann_only else "text",
                is_announcement=ann_only,
                content=(
                    f"Welcome to **{name}** on Sagittariuz Connect. "
                    f"{desc}"
                ),
            )
            session.add(welcome_msg)
            await session.flush()
            if company_wide:
                session.add(
                    PinnedMessage(
                        conversation_id=conv.id,
                        message_id=welcome_msg.id,
                        pinned_by_id=arjun.id,
                    )
                )

        # 7. Seed Engineering Core Group + Poll
        grp_conv = Conversation(
            type="group",
            created_by_id=vikram.id,
            last_message_at=now,
            last_message_preview="Vikram: Please cast your vote for the architecture sync day.",
        )
        session.add(grp_conv)
        await session.flush()
        eng_group = Group(
            conversation_id=grp_conv.id,
            owner_id=vikram.id,
            department_id=dept_map["ENG"].id,
            name="Core Platform & UX Squad",
            description="Cross-functional delivery squad for Sagittariuz Connect v1.0.",
        )
        session.add(eng_group)
        await session.flush()

        for u, g_role in [
            (vikram, "owner"),
            (ananya, "admin"),
            (rohan, "member"),
            (meera, "member"),
            (arjun, "admin"),
        ]:
            session.add(
                GroupMember(
                    group_id=eng_group.id,
                    user_id=u.id,
                    member_role=g_role,
                    added_by_id=vikram.id,
                )
            )
            session.add(
                ConversationMember(
                    conversation_id=grp_conv.id,
                    user_id=u.id,
                    is_pinned=(u.id in {vikram.id, ananya.id, rohan.id}),
                )
            )

        poll_msg = Message(
            conversation_id=grp_conv.id,
            sender_id=vikram.id,
            message_type="poll",
            content="What day should we schedule the company architecture review?",
        )
        session.add(poll_msg)
        await session.flush()

        poll = Poll(
            conversation_id=grp_conv.id,
            message_id=poll_msg.id,
            creator_id=vikram.id,
            question="What day should we schedule the company architecture review?",
            is_multiple_choice=False,
            is_anonymous=False,
            closes_at=now + timedelta(days=5),
        )
        session.add(poll)
        await session.flush()
        for idx, opt_label in enumerate(
            ["Tuesday 11:00 AM IST", "Wednesday 3:00 PM IST", "Thursday 10:30 AM IST"]
        ):
            session.add(
                PollOption(poll_id=poll.id, option_text=opt_label, position=idx)
            )

        # 8. Seed 1:1 Direct Conversation between Ananya and Rohan
        pair_ids = sorted([str(ananya.id), str(rohan.id)])
        dm_conv = Conversation(
            type="direct",
            direct_pair_key=f"{pair_ids[0]}:{pair_ids[1]}",
            created_by_id=ananya.id,
            last_message_at=now,
            last_message_preview="WebSocket ACK and Redis stream replay endpoints are green!",
        )
        session.add(dm_conv)
        await session.flush()
        session.add_all(
            [
                ConversationMember(
                    conversation_id=dm_conv.id, user_id=ananya.id, is_pinned=True
                ),
                ConversationMember(
                    conversation_id=dm_conv.id, user_id=rohan.id, is_pinned=True
                ),
            ]
        )
        session.add_all(
            [
                Message(
                    conversation_id=dm_conv.id,
                    sender_id=ananya.id,
                    message_type="text",
                    content="Hey Rohan, how are the WebSocket presence and stream replay checks looking?",
                ),
                Message(
                    conversation_id=dm_conv.id,
                    sender_id=rohan.id,
                    message_type="text",
                    content="WebSocket ACK and Redis stream replay endpoints are green!",
                ),
            ]
        )

        # 9. Seed Company Update Story & Colleague Story (24h expiry)
        session.add_all(
            [
                Story(
                    author_id=arjun.id,
                    media_type="text",
                    text_content="Sagittariuz Connect is now live across all offices! Welcome aboard.",
                    caption="Official Platform Launch",
                    emoji_badge="🚀",
                    background_style="navy",
                    is_company_update=True,
                    expires_at=now + timedelta(hours=24),
                ),
                Story(
                    author_id=meera.iyer if False else meera.id,
                    media_type="text",
                    text_content="Wrapped up dark/light theme contrast checks across desktop and mobile.",
                    caption="Design Systems Sprint",
                    emoji_badge="✨",
                    background_style="cobalt",
                    is_company_update=False,
                    expires_at=now + timedelta(hours=24),
                ),
            ]
        )

        # 10. Seed Scheduled Meeting & Personal Pocket note for Arjun
        mtg_conv = Conversation(
            type="meeting",
            created_by_id=ananya.id,
            last_message_at=now,
            last_message_preview="Meeting chat initialized",
        )
        session.add(mtg_conv)
        await session.flush()
        mtg = Meeting(
            host_id=ananya.id,
            conversation_id=mtg_conv.id,
            title="Q1 Product & Engineering Sync",
            description="Reviewing messaging reliability SLAs, LiveKit rollout, and mobile UX.",
            meeting_code="SGZ-Q1-SYNC",
            livekit_room="meeting-sgz-q1-sync",
            status="scheduled",
            scheduled_start=now + timedelta(hours=3),
            scheduled_end=now + timedelta(hours=4),
        )
        session.add(mtg)
        await session.flush()
        for participant, mrole in [
            (ananya, "host"),
            (arjun, "cohost"),
            (vikram, "attendee"),
            (rohan, "attendee"),
            (meera, "attendee"),
        ]:
            session.add(
                MeetingParticipant(
                    meeting_id=mtg.id,
                    user_id=participant.id,
                    role=mrole,
                    admission_status="admitted",
                )
            )
            session.add(
                ConversationMember(
                    conversation_id=mtg_conv.id, user_id=participant.id
                )
            )

        session.add(
            PocketItem(
                owner_id=arjun.id,
                item_type="note",
                folder="Architecture",
                tags=["security", "q1-goals"],
                title="Sagittariuz Security Checklist",
                content="Verify Argon2id parameters, HttpOnly cookie attributes, short-lived signed S3 URLs, and quarterly audit log exports.",
                is_pinned=True,
            )
        )

        await session.commit()
        logger.info("Sagittariuz Connect seed data initialized.")
    finally:
        if owns_session:
            await session.close()


if __name__ == "__main__":
    import asyncio

    asyncio.run(seed_database())
