import pytest
from collections import OrderedDict

collect_ignore = ["violations/test_analytics_window.py"]

_rows = OrderedDict()


@pytest.fixture(autouse=True)
def _fast_password_hasher(settings):
    settings.PASSWORD_HASHERS = [
        "django.contrib.auth.hashers.MD5PasswordHasher",
    ]


def pytest_addoption(parser):
    parser.addoption(
        "--table-detail",
        action="store_true",
        help="show one row per test function instead of one row per file",
    )


def pytest_runtest_logreport(report):
    if report.when == "call":
        if report.passed:
            outcome = "passed"
        elif report.failed:
            outcome = "failed"
        else:
            return
    elif report.when in ("setup", "teardown") and report.failed:
        outcome = "error"
    else:
        return

    parts = report.nodeid.split("::")
    path = parts[0]
    func = ".".join(parts[1:])
    key = (path, func) if _detail else (path, "")
    row = _rows.setdefault(key, {"passed": 0, "failed": 0, "error": 0})
    row[outcome] += 1


_detail = False


def pytest_configure(config):
    global _detail
    _detail = config.getoption("--table-detail", default=False)


def pytest_terminal_summary(terminalreporter):
    if not _rows:
        return
    cols = ["passed", "failed", "error"]
    header = ["filepath", "function"] + cols + ["SUBTOTAL"]
    lines = []
    tot = {c: 0 for c in cols}
    for (path, func), r in _rows.items():
        sub = sum(r[c] for c in cols)
        for c in cols:
            tot[c] += r[c]
        lines.append([path, func] + [str(r[c]) for c in cols] + [str(sub)])
    total_sub = sum(tot.values())
    footer = ["TOTAL", ""] + [str(tot[c]) for c in cols] + [str(total_sub)]

    all_rows = [header] + lines + [footer]
    widths = [max(len(row[i]) for row in all_rows) for i in range(len(header))]

    def fmt(row):
        return " | ".join(v.ljust(widths[i]) for i, v in enumerate(row))

    sep = "-+-".join("-" * w for w in widths)
    tw = terminalreporter
    tw.write_line("")
    tw.write_line(fmt(header))
    tw.write_line(sep)
    for row in lines:
        tw.write_line(fmt(row))
    tw.write_line(sep)
    tw.write_line(fmt(footer))