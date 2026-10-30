from enum import Enum

MAX_TAGS_PER_ENTITY = 20


class TagSort(str, Enum):
    DISPLAY_ORDER = "display_order"
    USAGE = "usage"


MAX_TAG_LIST_LIMIT = 100

# Icon and color keys are kebab-case names from the frontend's lists
APPEARANCE_KEY_MAX_LENGTH = 50
APPEARANCE_KEY_PATTERN = r"^[a-z0-9]+(-[a-z0-9]+)*$"
