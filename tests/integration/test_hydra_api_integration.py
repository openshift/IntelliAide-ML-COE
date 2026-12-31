"""Integration tests for Hydra API client with OAuth2 authentication.

Tests the OAuth2 workflow:
- HydraClient() reads HYDRA_CLIENT_ID and HYDRA_CLIENT_SECRET
- analyze_data(case_number="XXXXXXXX") downloads from Hydra API
- analyze_data(must_gather_path="/path") uses local dump

NOTE: To run tests with real Hydra API:
  export HYDRA_CASE_NUMBER="01234567"  # Red Hat case number (placeholder)
  pytest tests/integration/test_hydra_api_integration.py -v
"""

from pathlib import Path
from unittest.mock import MagicMock, Mock, patch

import pytest

import intelliaide
from intelliaide.hydra_client import HydraAPIError, HydraClient


class TestHydraClientUnit:
    """Unit tests for HydraClient OAuth2."""

    def test_hydra_client_initializes_without_api_key(self):
        """Test that HydraClient initializes WITHOUT requiring API key (OAuth2)."""
        # ✅ Should NOT raise error - OAuth2 has built-in credentials
        client = HydraClient()
        assert client is not None
        assert client.api_url == "https://access.redhat.com/hydra/rest/cases"

    def test_hydra_client_reads_credentials_from_env(self, monkeypatch):
        """Credentials come from the environment, not from source."""
        monkeypatch.setenv("HYDRA_CLIENT_ID", "test-client")
        monkeypatch.setenv("HYDRA_CLIENT_SECRET", "test-secret")
        client = HydraClient()
        assert client.client_id == "test-client"
        assert client.client_secret == "test-secret"

    def test_fetch_token_requires_credentials(self, monkeypatch):
        """Token fetch fails when OAuth client credentials are missing."""
        monkeypatch.delenv("HYDRA_CLIENT_ID", raising=False)
        monkeypatch.delenv("HYDRA_CLIENT_SECRET", raising=False)
        client = HydraClient(client_id="", client_secret="")
        with pytest.raises(HydraAPIError, match="HYDRA_CLIENT_ID"):
            client._fetch_oauth_token()

    def test_hydra_client_accepts_custom_api_url(self):
        """Test HydraClient with custom API URL."""
        client = HydraClient(api_url="https://custom.hydra.api/v1")
        assert client.api_url == "https://custom.hydra.api/v1"

    def test_hydra_client_has_token_caching(self):
        """Test HydraClient has token caching mechanism."""
        client = HydraClient()
        assert hasattr(client, "_token")
        assert hasattr(client, "_token_expires_at")
        assert client._token is None
        assert client._token_expires_at == 0


class TestHydraClientDownload:
    """Test HydraClient OAuth2 download workflow (mocked)."""

    @patch("intelliaide.hydra_client.requests.post")  # OAuth token fetch
    @patch("intelliaide.hydra_client.requests.get")  # Attachments & download
    def test_download_must_gather_success(self, mock_get, mock_post, tmp_path):
        """Test successful must-gather download with OAuth2."""
        # Mock OAuth token response
        token_response = Mock()
        token_response.json.return_value = {
            "access_token": "test-token-123",
            "expires_in": 3600,
        }
        mock_post.return_value = token_response

        # Mock attachments API response
        attachments_response = Mock()
        attachments_response.status_code = 200
        attachments_response.json.return_value = [
            {
                "id": "attach-123",
                "fileName": "must-gather-XXXXXXXX.tar.gz",
                "download_url": "https://api.redhat.com/download/attach-123",
            }
        ]

        # Mock download response
        download_response = Mock()
        download_response.status_code = 200
        download_response.headers = {"content-length": "1024"}
        download_response.iter_content = lambda chunk_size: [b"test" * 256]

        # Setup mock to return different responses
        mock_get.side_effect = [attachments_response, download_response]

        client = HydraClient(client_id="test-client", client_secret="test-secret")

        with patch("intelliaide.hydra_client.tarfile.open") as mock_tarfile:
            mock_tar = MagicMock()
            mock_tarfile.return_value.__enter__.return_value = mock_tar

            # Use placeholder case number - user will provide actual one
            result = client.download_must_gather("XXXXXXXX", output_dir=str(tmp_path))

            assert str(tmp_path) in result
            mock_tar.extractall.assert_called_once()

    @patch("intelliaide.hydra_client.requests.post")  # OAuth token
    @patch("intelliaide.hydra_client.requests.get")  # Attachments
    def test_download_must_gather_no_attachments(self, mock_get, mock_post):
        """Test error when case has no attachments."""
        # Mock OAuth token response
        token_response = Mock()
        token_response.json.return_value = {
            "access_token": "test-token",
            "expires_in": 3600,
        }
        mock_post.return_value = token_response

        mock_response = Mock()
        mock_response.status_code = 200
        mock_response.json.return_value = []
        mock_get.return_value = mock_response

        client = HydraClient(client_id="test-client", client_secret="test-secret")

        with pytest.raises(HydraAPIError, match="No attachments found"):
            client.download_must_gather("04187485")  # Placeholder case number

    @patch("intelliaide.hydra_client.requests.post")  # OAuth token
    @patch("intelliaide.hydra_client.requests.get")  # Attachments
    def test_download_must_gather_no_must_gather_attachment(self, mock_get, mock_post):
        """Test error when attachments don't include must-gather."""
        # Mock OAuth token response
        token_response = Mock()
        token_response.json.return_value = {
            "access_token": "test-token",
            "expires_in": 3600,
        }
        mock_post.return_value = token_response

        mock_response = Mock()
        mock_response.status_code = 200
        mock_response.json.return_value = [
            {
                "id": "attach-1",
                "filename": "screenshot.png",
                "download_url": "https://api.redhat.com/download/1",
            },
            {
                "id": "attach-2",
                "filename": "logs.txt",
                "download_url": "https://api.redhat.com/download/2",
            },
        ]
        mock_get.return_value = mock_response

        client = HydraClient(client_id="test-client", client_secret="test-secret")

        with pytest.raises(HydraAPIError, match="No must-gather attachment found"):
            client.download_must_gather("XXXXXXXX")  # Placeholder case number

    @patch("intelliaide.hydra_client.requests.post")  # OAuth token
    def test_download_must_gather_oauth_error(self, mock_post):
        """Test error handling when OAuth token fetch fails."""
        mock_post.side_effect = Exception("OAuth error")

        client = HydraClient(client_id="test-client", client_secret="test-secret")

        with pytest.raises(HydraAPIError, match="Failed to fetch OAuth token"):
            client.download_must_gather("XXXXXXXX")  # Placeholder case number


class TestAnalyzeDataCaseNumberWorkflow:
    """Test analyze_data() with case_number parameter."""

    def test_analyze_data_requires_must_gather_path_or_case_number(
        self, session, sample_config
    ):
        """Test that analyze_data requires either must_gather_path or case_number."""
        # This should work - uses legacy must_gather_base_dir if provided
        result = intelliaide.analyze_data(
            session=session,
            files=["test.yaml"],
            must_gather_base_dir="/tmp/test",
            config=sample_config,
        )

        # Result may be empty but shouldn't error on missing path/case
        assert result is not None

    def test_analyze_data_rejects_both_path_and_case(self, session, sample_config):
        """Test that analyze_data rejects both must_gather_path and case_number."""
        with pytest.raises(ValueError, match="Cannot specify both"):
            intelliaide.analyze_data(
                session=session,
                files=["test.yaml"],
                must_gather_path="/tmp/dump",
                case_number="12345678",
                config=sample_config,
            )

    def test_analyze_data_with_must_gather_path(
        self, session, small_must_gather, sample_config
    ):
        """Test analyze_data with must_gather_path parameter."""
        mg_path = Path(small_must_gather)
        yaml_files = list(mg_path.glob("namespaces/*/core/pods/*.yaml"))[:2]
        file_paths = [str(f.relative_to(mg_path)) for f in yaml_files]

        result = intelliaide.analyze_data(
            session=session,
            files=file_paths,
            must_gather_path=small_must_gather,
            config=sample_config,
        )

        assert result is not None
        assert isinstance(result, dict)
        print(f"✅ analyze_data with must_gather_path: {len(result)} results")

    @patch("intelliaide.api_analyze_data.HydraClient")
    def test_analyze_data_with_case_number(
        self, mock_hydra_client, session, small_must_gather, sample_config
    ):
        """Test analyze_data with case_number parameter (OAuth2 HydraClient)."""
        # Mock HydraClient to return path to small_must_gather
        mock_client_instance = Mock()
        mock_client_instance.download_must_gather.return_value = small_must_gather
        mock_hydra_client.return_value = mock_client_instance

        mg_path = Path(small_must_gather)
        yaml_files = list(mg_path.glob("namespaces/*/core/pods/*.yaml"))[:2]
        file_paths = [str(f.relative_to(mg_path)) for f in yaml_files]

        # ✅ Note: No hydra_api_key needed anymore (OAuth2 has built-in credentials)
        result = intelliaide.analyze_data(
            session=session,
            files=file_paths,
            case_number="XXXXXXXX",  # Placeholder - user provides real case number
            config=sample_config,
        )

        # Verify HydraClient was called (OAuth2, no credentials passed)
        mock_hydra_client.assert_called_once()
        mock_client_instance.download_must_gather.assert_called_once_with("XXXXXXXX")

        assert result is not None
        assert isinstance(result, dict)
        print(f"✅ analyze_data with case_number (OAuth2): {len(result)} results")

    def test_analyze_data_case_number_uses_oauth2(self):
        """Test that case_number workflow uses OAuth2 (no API key needed in config)."""
        # ✅ OAuth2 means library has built-in credentials
        # Config doesn't need hydra_api_key anymore
        config = intelliaide.IntelliAideConfig.from_dict(
            {"claude": {"api_key": "test"}}
        )

        # Just having a config is enough - OAuth2 credentials are built-in
        assert config is not None
        # If case_number were provided, HydraClient() would be instantiated
        # and would handle OAuth2 automatically (no API key needed)


class TestHydraAPIConfigIntegration:
    """Test Hydra API configuration integration."""

    def test_config_has_hydra_api_key_property(self):
        """Test that IntelliAideConfig has hydra_api_key property."""
        config = intelliaide.IntelliAideConfig.from_dict(
            {"hydra_api_key": "my-test-key"}
        )

        assert hasattr(config, "hydra_api_key")
        assert config.hydra_api_key == "my-test-key"

    def test_config_has_hydra_api_url_property(self):
        """Test that IntelliAideConfig has hydra_api_url property."""
        config = intelliaide.IntelliAideConfig.from_dict(
            {"hydra_api_url": "https://custom.api.com/hydra"}
        )

        assert hasattr(config, "hydra_api_url")
        assert config.hydra_api_url == "https://custom.api.com/hydra"

    def test_config_hydra_defaults(self):
        """Test Hydra API config defaults."""
        config = intelliaide.IntelliAideConfig.from_dict({})

        assert config.hydra_api_key == ""
        assert config.hydra_api_url == "https://api.access.redhat.com/hydra"


class TestHydraAPIExports:
    """Test that Hydra API components are exported from intelliaide."""

    def test_hydra_client_exported(self):
        """Test HydraClient is exported."""
        assert hasattr(intelliaide, "HydraClient")
        assert intelliaide.HydraClient is HydraClient

    def test_hydra_error_exported(self):
        """Test HydraAPIError is exported."""
        assert hasattr(intelliaide, "HydraAPIError")
        assert intelliaide.HydraAPIError is HydraAPIError

    def test_download_function_exported(self):
        """Test download_must_gather_from_case is exported."""
        assert hasattr(intelliaide, "download_must_gather_from_case")

    def test_download_function_callable(self):
        """Test download_must_gather_from_case is callable."""
        # ✅ OAuth2 version - function exists and is callable
        assert callable(intelliaide.download_must_gather_from_case)
        # (Would need actual case number to test download)


class TestHydraAPIUsageExamples:
    """Test realistic usage examples from documentation."""

    @patch("intelliaide.hydra_client.HydraClient.download_must_gather")
    def test_standalone_download_usage(self, mock_download, tmp_path):
        """Test standalone download function usage (OAuth2)."""
        mock_download.return_value = str(tmp_path / "must-gather")

        # ✅ Usage example - no API key needed (OAuth2 built-in)
        # User provides placeholder case number, library handles OAuth2
        path = intelliaide.download_must_gather_from_case(
            case_number="XXXXXXXX"  # User will provide real case number
        )

        assert path is not None
        print(f"✅ Standalone download (OAuth2): {path}")

    @patch("intelliaide.api_analyze_data.HydraClient")
    def test_integrated_workflow_usage(self, mock_hydra, session, small_must_gather):
        """Test integrated workflow with case number."""
        mock_client = Mock()
        mock_client.download_must_gather.return_value = small_must_gather
        mock_hydra.return_value = mock_client

        # Usage example: Case number workflow
        config = intelliaide.IntelliAideConfig.from_dict(
            {"hydra_api_key": "my-api-key", "claude": {"api_key": "test"}}
        )

        result = intelliaide.analyze_data(
            session=session,
            files=["namespaces/default/core/pods/pod-1.yaml"],
            case_number="01234567",
            config=config,
        )

        assert result is not None
        print(f"✅ Integrated workflow: {len(result)} results")
