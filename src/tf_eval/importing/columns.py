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

# Fields that must be present for a row to be evaluated.
REQUIRED = (STUDENT_ID, PS_NAME, PS_ID, TEAM_NAME, SUBMISSION_NAME, SUBMITTED_LINK)

# Identifier columns where Excel type-guessing could corrupt values (e.g. "1e60", "0674").
ID_COLUMNS = (STUDENT_ID, PS_ID)
