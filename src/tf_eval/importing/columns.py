"""The 19 source columns of the mentor-dashboard workbook, in their original order.

The first column is blank in the platform export. It is kept so outputs can
reproduce the source layout exactly.
"""

BLANK = ""
STUDENT_NAME = "Student Name"
STUDENT_EMAIL = "Student Email id"
STUDENT_ID = "Student Unique id"
STUDENT_PHONE = "Student Phone"
STUDENT_PROFILE = "Student Profile"
GENDER = "Gender"
ORG = "Org Name (College/Startup/Org)"
COHORT = "Cohort"
TFSPOC = "TFSPOC"
PS_NAME = "Problem Statement Name"
PS_ID = "Problem Statement Id"
TEAM_NAME = "Team Name"
STATUS = "Status"
STAGE = "Submission Stage"
SUBMISSION_NAME = "Submission Name"
SUBMITTED_FILE = "Submitted File"
SUBMITTED_LINK = "Submitted Github Link"  # mislabelled by the platform: holds the real work link
COMMENTS = "Submitted Assignment Comments"

SOURCE_COLUMNS = (
    BLANK, STUDENT_NAME, STUDENT_EMAIL, STUDENT_ID, STUDENT_PHONE, STUDENT_PROFILE,
    GENDER, ORG, COHORT, TFSPOC, PS_NAME, PS_ID, TEAM_NAME, STATUS, STAGE,
    SUBMISSION_NAME, SUBMITTED_FILE, SUBMITTED_LINK, COMMENTS,
)

# Other names the platform uses for the same column (the official sheets call the link column 'Submitted Link').
HEADER_ALIASES = {"Submitted Link": SUBMITTED_LINK}

# Fields that must be present for a row to be evaluated.
REQUIRED = (STUDENT_ID, PS_NAME, PS_ID, TEAM_NAME, SUBMISSION_NAME, SUBMITTED_LINK)

# Values every row needs before it can be evaluated. The student is identified by the Student Unique id, or by the
# Student Name when the id is blank (project owner's rule): a working submission is never skipped for a blank id alone.
REQUIRED_VALUES = (PS_NAME, PS_ID, SUBMISSION_NAME, SUBMITTED_LINK)  # a missing team name is allowed: the feedback says "your team"


def missing_values(get) -> list[str]:
    """Names of the required values a row lacks. `get` reads a column from the row (for example row.get)."""
    missing = [c for c in REQUIRED_VALUES if not get(c).strip()]
    if not get(STUDENT_ID).strip() and not get(STUDENT_NAME).strip():
        missing.append(f"{STUDENT_ID} or {STUDENT_NAME}")
    return missing


# Identifier columns where Excel type-guessing could corrupt values (e.g. "1e60", "0674").
ID_COLUMNS = (STUDENT_ID, PS_ID)
