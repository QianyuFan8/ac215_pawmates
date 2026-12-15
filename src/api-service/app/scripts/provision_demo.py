"""Set or rotate the passwords for the three seeded caregivers."""
from getpass import getpass

from .. import demo, passwords


def main() -> None:
    credentials = {}
    for email in demo.ACCOUNTS:
        password = getpass(f"Password for {email}: ")
        if not 15 <= len(password) <= 128:
            raise SystemExit("Enter a password with 15–128 characters.")
        if password != getpass(f"Confirm password for {email}: "):
            raise SystemExit("Passwords do not match.")
        credentials[email] = passwords.hash_new(password)
    try:
        linked = demo.provision(credentials)
    except ValueError as e:
        raise SystemExit(str(e)) from None
    for email, cases in linked.items():
        print(f"Email: {email}. Linked cases: {', '.join(cases)}.")


if __name__ == "__main__":
    main()
