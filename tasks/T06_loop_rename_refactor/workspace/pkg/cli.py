"""Command line entry point: `python -m pkg.cli`."""

from pkg.billing import calc_total

DEMO = [("widget", 3, 2.5), ("gadget", 1, 10.0)]


def main():
    print(f"demo order total: {calc_total(DEMO):.2f}")


if __name__ == "__main__":
    main()
