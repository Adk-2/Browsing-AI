"""Shared storage-only redaction; this module never grants browser permission."""


TOOLS = {"navigate", "fill", "click", "read_page", "get_links"}
PUBLIC_SELECTORS = {
    "#search-input", "placeholder=Search the local demo",
    "#search-button", 'role=button[name="Search"]',
}


def safe_goal(goal):
    verb = goal.split(maxsplit=1)[0].lower() if goal.strip() else ""
    return (verb.capitalize() + " [REDACTED]" if verb in
            {"search", "fill", "click", "navigate", "read", "open", "visit"}
            else "[REDACTED goal]")


def safe_arguments(arguments):
    if not isinstance(arguments, dict):
        return {"redacted": True}
    result = {}
    for key in ("selector", "text", "url"):
        if key in arguments:
            value = arguments[key]
            result[key] = (value if key == "selector" and isinstance(value, str)
                           and value in PUBLIC_SELECTORS else "[REDACTED]")
    if set(arguments) - {"selector", "text", "url"}:
        result["other_fields"] = "[REDACTED]"
    return result


def safe_error_category(error_category):
    categories = {"permission_denied", "invalid_tool_call", "missing_tool_call_id",
                  "browser_error", "browser_timeout", "interrupted"}
    return (error_category if error_category in categories else
            "other_error" if error_category is not None else None)
