import getpass
import sys

from app.admin.auth import hash_password


def main() -> None:
    if sys.stdin.isatty():
        password = getpass.getpass("Пароль: ")
        if getpass.getpass("Ещё раз: ") != password:
            sys.exit("Пароли не совпадают")
    else:
        password = sys.stdin.readline().rstrip("\n")
    if not password:
        sys.exit("Пустой пароль")
    print(hash_password(password))


if __name__ == "__main__":
    main()
