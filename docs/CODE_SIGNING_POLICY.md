# Code signing policy

**Status: Windows builds are currently unsigned.** The project applied to the
SignPath Foundation program in December 2026 but was not approved at that
time, so no certificate has been issued. This document describes the intended
signing process if a certificate becomes available.

**Planned: free code signing via [SignPath.io](https://signpath.io/), certificate by [SignPath Foundation](https://signpath.org/).**

This policy covers the Windows release artifacts of **XRD Toolkit**.

## Scope

- If signing is enabled, only Windows binaries built from this repository by
  the project's GitHub Actions workflow are submitted for signing.
- The artifact to be signed is `XRD Toolkit.exe` inside
  `XRD-Toolkit-windows.zip`.
- Third-party libraries bundled with the application (Qt/PySide6, pyFAI,
  NumPy, SciPy, Matplotlib, pymatgen, etc.) are not signed by this project;
  their respective licenses and notices are shipped in
  `packaging/THIRD_PARTY_NOTICES.txt`.
- macOS builds are **not** signed or notarized; SignPath Foundation only
  issues Windows Authenticode certificates.

## Team roles

The project currently has a single maintainer. If the team grows, this
section and the GitHub teams will be updated.

- **Authors / committers:** BIAN Chenze ([@xyyzzc3](https://github.com/xyyzzc3)) — repository owner; trusted to modify the source code.
- **Reviewers:** BIAN Chenze ([@xyyzzc3](https://github.com/xyyzzc3)) — external pull requests are reviewed by the maintainer before merge.
- **Approvers:** BIAN Chenze ([@xyyzzc3](https://github.com/xyyzzc3)) — would approve each SignPath signing request if signing is enabled, after checking that the release was built from this repository by GitHub Actions.

All team members use multi-factor authentication for GitHub; a SignPath
account would also use MFA if signing is enabled.

## Build and release

- Source: <https://github.com/xyyzzc3/xrd_toolkit>
- Releases: <https://github.com/xyyzzc3/xrd_toolkit/releases>
- CI: GitHub Actions, `windows-latest` runner (GitHub-hosted), Python 3.12,
  PyInstaller onedir.
- The Windows release artifact is built from the tagged commit by the
  workflow in `.github/workflows/release.yml`.
- When signing is enabled, every signing request is manually approved by the
  approver above.

## Privacy

**This program will not transfer any information to other networked systems
unless specifically requested by the user or the person installing or
operating it.**

Network access happens only when the user explicitly:

- opens the phase-library manager and refreshes/downloads an extension
  library; or
- clicks **Help → Check for updates**.

The application has no telemetry, does not upload experimental data, and
stores results on the user's own machine. See the
[user manual](使用说明.html) for details.

## Contact

BIAN Chenze — GitHub [@xyyzzc3](https://github.com/xyyzzc3). Use the contact
email on the GitHub profile.
