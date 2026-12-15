"""Set or rotate the passwords for the three seeded caregivers."""
from getpass import getpass

from .. import demo, passwords


def main() -> None:
    credentials = {}
    for username in demo.ACCOUNTS:
        password = getpass(f"Password for {username}: ")
        if not 15 <= len(password) <= 128:
            raise SystemExit("Enter a password with 15–128 characters.")
        if password != getpass(f"Confirm password for {username}: "):
            raise SystemExit("Passwords do not match.")
        credentials[username] = passwords.hash_new(password)
    try:
        linked = demo.provision(credentials)
    except ValueError as e:
        raise SystemExit(str(e)) from None
    for username, cases in linked.items():
        print(f"Username: {username}. Linked cases: {', '.join(cases)}.")


if __name__ == "__main__":
    main()
