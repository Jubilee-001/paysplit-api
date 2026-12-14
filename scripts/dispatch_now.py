import logging

from app.payouts import dispatch_pending

logging.basicConfig(level=logging.INFO)


def main() -> None:
    dispatch_pending()
    print("dispatch finished")


if __name__ == "__main__":
    main()