"""One-time F1 TV sign-in for fastf1 3.10 (native PingOne flow).

Credentials are entered interactively in THIS terminal (password masked) —
never passed on the command line or via environment variables, so they do
not appear in shell history or process listings.

NOTE: the token is stored per-user at ~/.local/share/fastf1/f1auth_token.json
(platformdirs user_data_dir). Run this as the same user that will later run
the fastf1 fetches, or fastf1 will not find the stored token.
"""
import os
import sys

# Force the interactive-prompt path (no env-var shortcut).
os.environ.pop("F1_USERNAME", None)
os.environ.pop("F1_PASSWORD", None)

from fastf1.internals.f1account.login import default_login
from fastf1.internals.f1account.tokens import TokenManager

print("F1 TV sign-in starting. Enter the F1 account username, then the", file=sys.stderr)
print("password (masked). This happens in the terminal, not in chat.", file=sys.stderr)

# TokenManager requires the sign-in callable (fastf1 instantiates it the
# same way internally: TokenManager(auth_func=...)). get(force_renew=True)
# prompts for credentials, stores the token, and returns it — so there is
# no separate store() step.
mgr = TokenManager(default_login)
token = mgr.get(force_renew=True)

stored = mgr.get_stored()
print(f"\nOK: signed in. Token stored at {mgr._token_path}")
print(f"Valid until: {token.claims.get('exp', 'unknown')} (unix ts)")
print(f"Stored token readable: {stored is not None}")