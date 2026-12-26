"""Run `jarvis connect gmail` on a machine with no browser.

OpenJarvis only tries to open the sign-in link. This prints it instead.
"""

import sys


def show(url):
    print(f"\nOpen this link in a browser:\n\n{url}\n", flush=True)


def main():
    from openjarvis.cli import main as jarvis
    from openjarvis.connectors import oauth

    oauth.open_browser = show
    sys.argv = ["jarvis", "connect", "gmail"]
    jarvis()


if __name__ == "__main__":
    main()
