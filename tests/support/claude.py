"""The file of a factory's Claude Code token: what both its readers, the launcher and `factory runtime logins`, refuse."""
TOKEN = 'sk-ant-oat01-' + 'A' * 60
# The text and the mode of the file.
REFUSED_TOKENS = ((f'{TOKEN}\n2026-12-22\n', 0o644), (f'{TOKEN}\n2026-12-22\n', 0o400), (f'{TOKEN}\n', 0o600), ('', 0o600),
                  ('another\n2026-12-22\n', 0o600), (f'{TOKEN}\n2026-12-22\nmore\n', 0o600), (f'{TOKEN}\nyesterday\n', 0o600),
                  (f'{TOKEN}\n2026-02-31\n', 0o600), (f'{TOKEN}\n20261222\n', 0o600), (f'{TOKEN}\n2026-W52-2\n', 0o600))
