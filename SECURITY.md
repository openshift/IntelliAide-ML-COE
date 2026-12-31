# Security Policy

## Reporting a vulnerability

IntelliAide-ML-COE is an openshift org project. Please report security
vulnerabilities responsibly:

- Red Hat product security: <https://access.redhat.com/security/team/contact>
- For issues in this repository specifically, contact the maintainers listed
  in [OWNERS](OWNERS) or use GitHub's private vulnerability reporting
  (Security → Report a vulnerability).

Please do **not** open public issues for suspected vulnerabilities.

## Scope

This repository contains an offline Python library that analyzes OpenShift
must-gather archives. It processes untrusted input (must-gather content), so
reports should include the input that triggers the problem whenever possible.
