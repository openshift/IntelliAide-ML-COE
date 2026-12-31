"""
Hydra API client for downloading must-gather dumps from Red Hat support cases.

Uses Red Hat OAuth2 client credentials from the environment.
Set HYDRA_CLIENT_ID and HYDRA_CLIENT_SECRET. Do not store them in source.
"""

import base64
import os
import re
import tarfile
import tempfile
from typing import Optional
from urllib.parse import urlencode

import requests


class HydraAPIError(Exception):
    """Error communicating with Hydra API."""

    pass


class HydraClient:
    """Client for the Red Hat Hydra API.

    OAuth client id and secret come from HYDRA_CLIENT_ID and HYDRA_CLIENT_SECRET,
    or from the client_id and client_secret arguments.
    """

    # Red Hat OAuth2 application credentials (registered with Red Hat)
    # These are the SAME credentials the web app uses
    SSO_TOKEN_URL = "https://sso.redhat.com/auth/realms/redhat-external/protocol/openid-connect/token"

    # Regex pattern for must-gather archives (matches web app implementation)
    # Matches: must-gather-xxx.tar.gz, must_gather.zip, ocp-must-gather.tar, etc.
    _MG_PATTERN = re.compile(
        r"must[-_]?gather.*\.(zip|tar\.gz|tgz|tar\.bz2|tar)$",
        re.IGNORECASE,
    )

    def __init__(
        self,
        api_url: Optional[str] = None,
        client_id: Optional[str] = None,
        client_secret: Optional[str] = None,
    ):
        """Initialize the Hydra client.

        Parameters
        ----------
        api_url : str, optional
            Hydra API base URL. Defaults to the Red Hat production API.
        client_id : str, optional
            OAuth client id. Defaults to HYDRA_CLIENT_ID.
        client_secret : str, optional
            OAuth client secret. Defaults to HYDRA_CLIENT_SECRET.
        """
        self.api_url = api_url or "https://access.redhat.com/hydra/rest/cases"
        self.attachments_url = "https://attachments.access.redhat.com/hydra/rest/cases"
        self.client_id = (
            client_id
            if client_id is not None
            else os.environ.get("HYDRA_CLIENT_ID", "")
        )
        self.client_secret = (
            client_secret
            if client_secret is not None
            else os.environ.get("HYDRA_CLIENT_SECRET", "")
        )
        self._token = None
        self._token_expires_at = 0

    def download_must_gather(
        self, case_number: str, output_dir: Optional[str] = None
    ) -> str:
        """Download must-gather dump for a given case number.

        Parameters
        ----------
        case_number : str
            Red Hat support case number (e.g., "01234567")
        output_dir : str, optional
            Directory to extract must-gather to. If not provided, uses temp directory.

        Returns
        -------
        str
            Path to extracted must-gather directory.

        Raises
        ------
        HydraAPIError
            If download fails or case not found.
        """
        # Normalize case number (remove any non-digits)
        case_number = "".join(filter(str.isdigit, case_number))

        print(f"[Hydra API] Downloading must-gather for case {case_number}...")

        # Step 1: Get attachments for case
        attachments = self._get_case_attachments(case_number)

        if not attachments:
            raise HydraAPIError(f"No attachments found for case {case_number}")

        # Step 2: Find must-gather attachment
        must_gather_attachment = self._find_must_gather_attachment(attachments)

        if not must_gather_attachment:
            raise HydraAPIError(
                f"No must-gather attachment found for case {case_number}"
            )

        # Step 3: Download attachment
        attachment_id = must_gather_attachment.get(
            "uuid"
        ) or must_gather_attachment.get("id")
        download_url = (
            must_gather_attachment.get("download_url")
            or f"{self.attachments_url}/{case_number}/attachments/{attachment_id}"
        )

        tarball_path = self._download_attachment(download_url, case_number)

        # Step 4: Extract tarball
        extract_dir = output_dir or tempfile.mkdtemp(
            prefix=f"must-gather-{case_number}-"
        )
        self._extract_tarball(tarball_path, extract_dir)

        print(f"[Hydra API] ✅ Must-gather extracted to: {extract_dir}")

        return extract_dir

    def _fetch_oauth_token(self) -> str:
        """Fetch OAuth2 access token from Red Hat SSO.

        This is the SAME auth flow the web app uses.
        """
        import time

        # If we have a valid token, return it
        if self._token and time.time() < self._token_expires_at:
            return self._token

        if not self.client_id or not self.client_secret:
            raise HydraAPIError(
                "Set HYDRA_CLIENT_ID and HYDRA_CLIENT_SECRET, "
                "or pass client_id and client_secret."
            )

        print("[Hydra OAuth] Fetching access token from Red Hat SSO...")

        body = urlencode(
            {
                "grant_type": "client_credentials",
                "scope": "api.customer_case_management",
            }
        ).encode("utf-8")

        credentials = f"{self.client_id}:{self.client_secret}"
        b64_creds = base64.b64encode(credentials.encode("utf-8")).decode("ascii")

        headers = {
            "Content-Type": "application/x-www-form-urlencoded",
            "Authorization": f"Basic {b64_creds}",
        }

        try:
            response = requests.post(
                self.SSO_TOKEN_URL, data=body, headers=headers, timeout=30
            )
            response.raise_for_status()

            token_data = response.json()
            self._token = token_data.get("access_token")
            expires_in = token_data.get("expires_in", 3600)

            import time

            self._token_expires_at = time.time() + (
                expires_in - 60
            )  # Refresh before expiry

            print(f"[Hydra OAuth] ✓ Token acquired (expires in {expires_in}s)")
            return self._token

        except Exception as e:
            raise HydraAPIError(f"Failed to fetch OAuth token: {e}")

    def _get_case_attachments(self, case_number: str) -> list:
        """Get list of attachments for a case."""
        token = self._fetch_oauth_token()

        # ✅ Base URL already includes /rest/cases, just append case_number and /attachments
        url = f"{self.api_url}/{case_number}/attachments"
        headers = {"Authorization": f"Bearer {token}", "Accept": "application/json"}

        try:
            response = requests.get(url, headers=headers, timeout=30)
            response.raise_for_status()
            data = response.json()

            # Handle different response formats
            if isinstance(data, list):
                return data
            elif isinstance(data, dict) and "attachments" in data:
                return data["attachments"]
            else:
                return []

        except Exception as e:
            raise HydraAPIError(
                f"Failed to get attachments for case {case_number}: {e}"
            )

    def _find_must_gather_attachment(self, attachments: list) -> Optional[dict]:
        """Find must-gather attachment using same logic as web app.

        Matches files like:
        - must-gather-xxx.tar.gz
        - ocp-must-gather.tar
        - must_gather.zip
        - MUST-GATHER-RIDGE.TAR.BZ2

        Uses REGEX pattern (not substring match) for accurate detection.
        """
        for attachment in attachments:
            # Extract filename from response (API uses "fileName" and "name")
            # Note: NOT "filename" (lowercase) - that's not in the API response
            filename = attachment.get("fileName") or attachment.get("name") or ""

            # Use REGEX pattern matching (exactly like web app) instead of substring search
            # This ensures we only match actual compressed archives, not .txt/.log/.pdf files
            if self._MG_PATTERN.search(filename):
                return attachment

        return None

    def _download_attachment(self, url: str, case_number: str) -> str:
        """Download attachment to temp file."""
        token = self._fetch_oauth_token()

        headers = {
            "Authorization": f"Bearer {token}",
        }

        try:
            print(f"[Hydra API] Downloading from {url}...")
            response = requests.get(url, headers=headers, timeout=300, stream=True)
            response.raise_for_status()

            # Save to temp file
            temp_file = tempfile.NamedTemporaryFile(
                delete=False, suffix=".tar.gz", prefix=f"must-gather-{case_number}-"
            )

            # Download in chunks
            downloaded = 0

            with open(temp_file.name, "wb") as f:
                for chunk in response.iter_content(chunk_size=8192):
                    if chunk:
                        f.write(chunk)
                        downloaded += len(chunk)

                        # Show progress every 10MB
                        if downloaded % (10 * 1024 * 1024) == 0:
                            mb = downloaded / (1024 * 1024)
                            print(f"[Hydra API] Downloaded {mb:.1f} MB...")

            print(
                f"[Hydra API] ✅ Download complete: {downloaded / (1024 * 1024):.1f} MB"
            )
            return temp_file.name

        except requests.RequestException as e:
            raise HydraAPIError(f"Failed to download attachment: {e}")

    def _extract_tarball(self, tarball_path: str, extract_dir: str):
        """Extract tarball to directory."""
        try:
            print(f"[Hydra API] Extracting to {extract_dir}...")

            os.makedirs(extract_dir, exist_ok=True)

            with tarfile.open(tarball_path, "r:*") as tar:
                tar.extractall(path=extract_dir)

            # Clean up tarball
            os.remove(tarball_path)

            print("[Hydra API] ✅ Extraction complete")

        except (tarfile.TarError, OSError) as e:
            raise HydraAPIError(f"Failed to extract tarball: {e}")


def download_must_gather_from_case(
    case_number: str,
    hydra_api_key: Optional[str] = None,
    hydra_api_url: Optional[str] = None,
    output_dir: Optional[str] = None,
) -> str:
    """Download must-gather dump from Hydra API given case number.

    Convenience function for one-off downloads.

    Parameters
    ----------
    case_number : str
        Red Hat support case number
    hydra_api_key : str, optional
        Hydra API key (or set HYDRA_API_KEY env var)
    hydra_api_url : str, optional
        Hydra API URL (uses default if not provided)
    output_dir : str, optional
        Where to extract (uses temp dir if not provided)

    Returns
    -------
    str
        Path to extracted must-gather directory

    Examples
    --------
    >>> path = download_must_gather_from_case("01234567")
    >>> print(f"Must-gather at: {path}")
    """
    # ✅ OAuth2 - no API key parameter needed
    client = HydraClient(api_url=hydra_api_url) if hydra_api_url else HydraClient()
    return client.download_must_gather(case_number, output_dir=output_dir)
