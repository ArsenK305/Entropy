import re
import unittest
from pathlib import Path


PROJECT_ROOT = Path(__file__).resolve().parents[1]
CONFIGMAP_PATH = PROJECT_ROOT / "k8s" / "demo" / "10-config.yaml"
KUSTOMIZATION_PATH = PROJECT_ROOT / "k8s" / "demo" / "kustomization.yaml"
CI_WORKFLOW_PATH = PROJECT_ROOT / ".github" / "workflows" / "ci.yml"


class KubernetesDemoConfigMapTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.config = CONFIGMAP_PATH.read_text(encoding="utf-8")
        cls.data_keys = set(
            re.findall(r"^  ([A-Z][A-Z0-9_]*):", cls.config, flags=re.MULTILINE)
        )

    def test_demo_mode_and_network_preview_settings_are_explicit(self):
        self.assertIn('ENTROPY_MODE: "demo"', self.config)
        self.assertIn('ENTROPY_HOST: "0.0.0.0"', self.config)
        self.assertIn('ENTROPY_MINIAPP_PREVIEW: "1"', self.config)
        self.assertIn('ENTROPY_TELEGRAM_POLLING: "0"', self.config)

    def test_configmap_does_not_define_credentials_or_unused_integrations(self):
        credential_keys = {
            key
            for key in self.data_keys
            if key.endswith(("_KEY", "_PASSWORD", "_TOKEN"))
        }
        unused_integration_keys = {
            "TELEGRAM_MINIAPP_URL",
            "ENTROPY_N8N_WEBHOOK_URL",
            "ENTROPY_RAG_SEARCH_WEBHOOK_URL",
            "ENTROPY_DATABASE_URL",
        }

        self.assertFalse(
            credential_keys,
            f"Credentials must not be in ConfigMap: {credential_keys}",
        )
        self.assertFalse(
            self.data_keys & unused_integration_keys,
            "Disabled integration settings must not be in the demo ConfigMap.",
        )


class KubernetesDemoManifestTests(unittest.TestCase):
    def test_kustomization_lists_all_demo_manifests(self):
        kustomization = KUSTOMIZATION_PATH.read_text(encoding="utf-8")
        expected_resources = {
            "00-namespace.yaml",
            "10-config.yaml",
            "20-postgres.yaml",
            "30-migration-job.yaml",
            "40-backend.yaml",
            "50-frontend.yaml",
        }
        resources = set(
            re.findall(r"^  - ([A-Za-z0-9._-]+\.yaml)$", kustomization, flags=re.MULTILINE)
        )

        self.assertEqual(resources, expected_resources)

    def test_ci_schema_validation_skips_the_kustomize_configuration_file(self):
        workflow = CI_WORKFLOW_PATH.read_text(encoding="utf-8")

        self.assertIn("-ignore-filename-pattern", workflow)
        self.assertIn("kustomization\\.yaml", workflow)


class KubernetesDemoWorkloadSecurityTests(unittest.TestCase):
    def test_postgres_statefulset_uses_an_immutable_image_digest(self):
        manifest = (
            PROJECT_ROOT / "k8s" / "demo" / "20-postgres.yaml"
        ).read_text(encoding="utf-8")

        self.assertRegex(
            manifest,
            r"(?m)^          image: postgres:16-alpine@sha256:[a-f0-9]{64}$",
        )

    def test_demo_services_are_internal_cluster_ip_only(self):
        for manifest_name in (
            "20-postgres.yaml",
            "40-backend.yaml",
            "50-frontend.yaml",
        ):
            with self.subTest(manifest=manifest_name):
                manifest = (
                    PROJECT_ROOT / "k8s" / "demo" / manifest_name
                ).read_text(encoding="utf-8")
                service_document = manifest.split("---", maxsplit=1)[0]

                self.assertRegex(service_document, r"(?m)^kind: Service$")
                self.assertRegex(service_document, r"(?m)^  type: ClusterIP$")
                self.assertNotRegex(
                    service_document,
                    r"(?m)^  type: (?:NodePort|LoadBalancer)$",
                )
                self.assertNotIn("externalIPs:", service_document)

    def test_backend_grace_period_covers_one_bounded_live_turn(self):
        manifest = (
            PROJECT_ROOT / "k8s" / "demo" / "40-backend.yaml"
        ).read_text(encoding="utf-8")

        self.assertRegex(
            manifest,
            r"(?m)^      terminationGracePeriodSeconds: 300$",
        )

    def test_app_and_migration_containers_have_read_only_roots_and_tmp_volumes(self):
        for manifest_name in (
            "30-migration-job.yaml",
            "40-backend.yaml",
            "50-frontend.yaml",
        ):
            with self.subTest(manifest=manifest_name):
                manifest = (
                    PROJECT_ROOT / "k8s" / "demo" / manifest_name
                ).read_text(encoding="utf-8")

                self.assertIn("runAsNonRoot: true", manifest)
                self.assertIn("allowPrivilegeEscalation: false", manifest)
                self.assertIn("readOnlyRootFilesystem: true", manifest)
                self.assertIn("mountPath: /tmp", manifest)
                self.assertRegex(
                    manifest,
                    r"(?m)^\s+emptyDir:\s*\n\s+sizeLimit: 64Mi$",
                )

    def test_migration_job_has_bounded_resource_requests_and_limits(self):
        manifest = (
            PROJECT_ROOT / "k8s" / "demo" / "30-migration-job.yaml"
        ).read_text(encoding="utf-8")

        self.assertRegex(
            manifest,
            r"(?m)^\s+resources:\s*\n"
            r"\s+requests:\s*\n"
            r"\s+cpu: 50m\s*\n"
            r"\s+memory: 128Mi\s*\n"
            r"\s+limits:\s*\n"
            r"\s+cpu: 500m\s*\n"
            r"\s+memory: 256Mi$",
        )


class KubernetesDemoLauncherTests(unittest.TestCase):
    def test_empty_context_output_is_normalized_before_trim(self):
        for script_name in ("k8s-demo-up.ps1", "k8s-demo-down.ps1"):
            with self.subTest(script=script_name):
                script = (
                    PROJECT_ROOT / "scripts" / script_name
                ).read_text(encoding="utf-8")

                if script_name == "k8s-demo-up.ps1":
                    self.assertIn("$contextResult = Invoke-NativeCapture", script)
                    self.assertIn("$contextExitCode = $contextResult.ExitCode", script)
                    self.assertIn("$contextOutput = $contextResult.Output", script)
                else:
                    self.assertIn("$contextExitCode = $LASTEXITCODE", script)
                self.assertIn(
                    "$context = (@($contextOutput) -join [Environment]::NewLine).Trim()",
                    script,
                )

    def test_empty_docker_output_is_normalized_before_trim(self):
        script = (
            PROJECT_ROOT / "scripts" / "k8s-demo-up.ps1"
        ).read_text(encoding="utf-8")

        self.assertIn("$dockerInfoResult = Invoke-NativeCapture", script)
        self.assertIn("$dockerInfoExitCode = $dockerInfoResult.ExitCode", script)
        self.assertIn("$containerOsOutput = $dockerInfoResult.Output", script)
        self.assertIn(
            "$containerOs = (@($containerOsOutput) -join [Environment]::NewLine).Trim()",
            script,
        )

    def test_up_checks_cluster_api_before_building_images(self):
        script = (
            PROJECT_ROOT / "scripts" / "k8s-demo-up.ps1"
        ).read_text(encoding="utf-8")

        cluster_check = script.index("$clusterResult = Invoke-NativeCapture")
        first_image_build = script.index(
            "Invoke-CheckedNative -Command 'docker' -Arguments @('build'"
        )

        self.assertLess(cluster_check, first_image_build)
        self.assertIn("$clusterExitCode = $clusterResult.ExitCode", script[cluster_check:first_image_build])
        self.assertIn("$clusterOutput = $clusterResult.Output", script[cluster_check:first_image_build])
        self.assertIn("if ($clusterExitCode -ne 0)", script[cluster_check:first_image_build])
        self.assertIn(r"$_ -match '\sReady\s'", script[cluster_check:first_image_build])

    def test_down_checks_cluster_api_before_scaling_workloads(self):
        script = (
            PROJECT_ROOT / "scripts" / "k8s-demo-down.ps1"
        ).read_text(encoding="utf-8")

        cluster_check = script.index("& kubectl get nodes --no-headers *> $null")
        workload_scale = script.index("kubectl scale")

        self.assertLess(cluster_check, workload_scale)
        self.assertIn("$clusterExitCode = $LASTEXITCODE", script[cluster_check:workload_scale])
        self.assertIn("if ($clusterExitCode -ne 0)", script[cluster_check:workload_scale])


if __name__ == "__main__":
    unittest.main()
