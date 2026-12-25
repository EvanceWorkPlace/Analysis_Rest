import re


def is_valid_deriv_app_id(value):
    return bool(re.fullmatch(r"[A-Za-z0-9_-]+", str(value).strip()))
