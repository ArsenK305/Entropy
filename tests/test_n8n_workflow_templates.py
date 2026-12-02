import json
import re
import shutil
import subprocess
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
TEMPLATE_PATH = ROOT / "n8n" / "workflows" / "entropy-rag-drive-index.template.json"


class DriveIndexWorkflowTemplateTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.raw = TEMPLATE_PATH.read_text(encoding="utf-8")
        cls.workflow = json.loads(cls.raw)
        cls.nodes = cls.workflow["nodes"]
        cls.nodes_by_name = {node["name"]: node for node in cls.nodes}

    def test_template_is_inactive_and_has_no_runtime_or_credential_data(self):
        self.assertIs(self.workflow["active"], False)
        self.assertNotIn("id", self.workflow)
        self.assertNotIn("pinData", self.workflow)
        self.assertNotIn("meta", self.workflow)
        self.assertTrue(all("credentials" not in node for node in self.nodes))

    def test_all_workflow_exports_are_inactive_and_credential_free(self):
        for path in sorted((ROOT / "n8n" / "workflows").glob("*.json")):
            with self.subTest(workflow=path.name):
                workflow = json.loads(path.read_text(encoding="utf-8"))
                self.assertIs(workflow["active"], False)
                self.assertNotIn("id", workflow)
                self.assertNotIn("pinData", workflow)
                meta = workflow.get("meta") or {}
                if "templateCredsSetupCompleted" in meta:
                    self.assertIs(meta["templateCredsSetupCompleted"], False)
                self.assertTrue(all("credentials" not in node for node in workflow["nodes"]))

    def test_drive_folders_are_explicit_placeholders(self):
        self.assertEqual(
            self.nodes_by_name["Find career documents"]["parameters"]["filter"]["folderId"]["value"],
            "REPLACE_WITH_CAREER_FOLDER_ID",
        )
        self.assertEqual(
            self.nodes_by_name["Find product documents"]["parameters"]["filter"]["folderId"]["value"],
            "REPLACE_WITH_ENTROPY_PRODUCT_FOLDER_ID",
        )

    def test_synthetic_candidate_is_classified_before_chunking(self):
        chunker = self.nodes_by_name["Chunk and prepare points"]["parameters"]["jsCode"]

        classification_position = chunker.index("const isSyntheticCareerCandidate")
        chunking_position = chunker.index("const chunks = []")
        self.assertLess(classification_position, chunking_position)
        self.assertIn("normalizedTitle === 'mock_candidate.md'", chunker)
        self.assertIn("normalizedText.includes('career-mock-candidate-001')", chunker)
        self.assertIn("normalizedText.includes('синтетические тестовые данные')", chunker)
        self.assertIn(
            "kind: isSyntheticCareerCandidate ? 'mock' : 'drive'",
            chunker,
        )

    def test_code_node_marks_every_chunk_using_whole_file_classification(self):
        node = shutil.which("node")
        if not node:
            self.fail("Node.js is required to execute the n8n Code node template")

        chunker = self.nodes_by_name["Chunk and prepare points"]["parameters"]["jsCode"]
        long_prefix = "Подтверждённый фрагмент опыта. " * 130
        late_marker = "\nСтатус: синтетические тестовые данные.\n"
        long_suffix = "Вымышленный фрагмент для поиска. " * 180
        files = [
            {
                "id": "renamed-synthetic-profile",
                "scope": "career",
                "name": "Imported notes.md",
                "extractedText": long_prefix + late_marker + long_suffix,
            },
            {
                "id": "named-synthetic-profile",
                "scope": "career",
                "name": "mock_candidate.md",
                "extractedText": "Кандидат для тестирования. " * 320,
            },
            {
                "id": "confirmed-career-profile",
                "scope": "career",
                "name": "career_profile.md",
                "extractedText": "Подтверждённый навык: Python. " * 320,
            },
            {
                "id": "product-mock-wording",
                "scope": "entropy_product",
                "name": "mock_candidate.md",
                "extractedText": "Синтетические тестовые данные о продукте. " * 320,
            },
        ]
        inputs = json.dumps([{"json": item} for item in files], ensure_ascii=True)
        script = (
            "function runCodeNode() {\n"
            f"  const $input = {{ all: () => {inputs} }};\n"
            + chunker
            + "\n}\nconsole.log(JSON.stringify(runCodeNode()));\n"
        )
        completed = subprocess.run(
            [node, "-"],
            cwd=ROOT,
            check=False,
            capture_output=True,
            text=True,
            input=script,
            timeout=10,
        )
        self.assertEqual(completed.returncode, 0, completed.stderr)
        groups = {
            item["json"]["source_id"]: item["json"]["points"]
            for item in json.loads(completed.stdout)
        }

        self.assertGreaterEqual(len(groups["renamed-synthetic-profile"]), 2)
        self.assertNotIn(
            "синтетические тестовые данные",
            groups["renamed-synthetic-profile"][0]["vector"]["text"].casefold(),
        )
        for source_id in ("renamed-synthetic-profile", "named-synthetic-profile"):
            with self.subTest(source_id=source_id):
                self.assertGreaterEqual(len(groups[source_id]), 2)
                self.assertTrue(
                    all(point["payload"]["kind"] == "mock" for point in groups[source_id])
                )

        self.assertTrue(
            all(
                point["payload"]["kind"] == "drive"
                for point in groups["confirmed-career-profile"]
            )
        )
        self.assertTrue(
            all(
                point["payload"]["kind"] == "drive"
                for point in groups["product-mock-wording"]
            )
        )

    def test_node_ids_and_all_connections_are_valid(self):
        names = {node["name"] for node in self.nodes}
        node_ids = [node.get("id") for node in self.nodes]
        self.assertEqual(len(names), len(self.nodes))
        self.assertTrue(all(node_ids))
        self.assertEqual(len(set(node_ids)), len(node_ids))

        for source_name, output_groups in self.workflow["connections"].items():
            self.assertIn(source_name, names)
            for branches in output_groups.values():
                for branch in branches:
                    for connection in branch:
                        self.assertIn(connection["node"], names)

    def test_template_contains_no_common_secret_formats(self):
        secret_patterns = (
            r"(?i)sk-proj-[A-Za-z0-9_-]{20,}",
            r"(?i)\b\d{8,}:[A-Za-z0-9_-]{25,}",
            r"\beyJ[A-Za-z0-9_-]{20,}\.[A-Za-z0-9_-]{20,}\.[A-Za-z0-9_-]{20,}",
            r"(?i)bearer\s+[A-Za-z0-9._~-]{20,}",
        )
        for pattern in secret_patterns:
            self.assertIsNone(re.search(pattern, self.raw))

    def test_search_template_returns_drive_source_links(self):
        search = json.loads((ROOT / "n8n" / "workflows" / "entropy-rag-search.json").read_text(encoding="utf-8"))
        formatter = next(node for node in search["nodes"] if node["name"] == "Format cited results")

        self.assertIn("source_url: point.payload?.source_url ?? null", formatter["parameters"]["jsCode"])
        self.assertIn("kind: point.payload?.kind ?? null", formatter["parameters"]["jsCode"])

    def test_seed_creates_source_id_index_before_upserting_mock_points(self):
        seed_path = ROOT / "n8n" / "workflows" / "entropy-rag-seed-mock.json"
        seed = json.loads(seed_path.read_text(encoding="utf-8"))
        nodes = {node["name"]: node for node in seed["nodes"]}
        index_node = nodes["Index source_id filter"]
        scope_index_node = nodes["Index scope filter"]

        self.assertEqual(scope_index_node["parameters"]["method"], "PUT")
        self.assertIn("/collections/entropy_knowledge/index?wait=true", scope_index_node["parameters"]["url"])
        self.assertIn("field_name: 'scope'", scope_index_node["parameters"]["jsonBody"])
        self.assertIn("field_schema: 'keyword'", scope_index_node["parameters"]["jsonBody"])
        self.assertEqual(index_node["parameters"]["method"], "PUT")
        self.assertIn("/collections/entropy_knowledge/index?wait=true", index_node["parameters"]["url"])
        self.assertIn("field_name: 'source_id'", index_node["parameters"]["jsonBody"])
        self.assertIn("field_schema: 'keyword'", index_node["parameters"]["jsonBody"])

        connections = seed["connections"]
        self.assertEqual(
            connections["Index scope filter"]["main"][0][0]["node"],
            "Index source_id filter",
        )
        self.assertEqual(
            connections["Index source_id filter"]["main"][0][0]["node"],
            "Prepare mock points",
        )


class SearchWorkflowTemplateTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.path = ROOT / "n8n" / "workflows" / "entropy-rag-search.json"
        cls.raw = cls.path.read_text(encoding="utf-8")
        cls.workflow = json.loads(cls.raw)
        cls.nodes = {node["name"]: node for node in cls.workflow["nodes"]}

    def _run_code_node(self, node_name, input_value, request_value=None):
        code = self.nodes[node_name]["parameters"]["jsCode"]
        input_json = json.dumps(input_value, ensure_ascii=False)
        request_json = json.dumps(request_value, ensure_ascii=False)
        script = (
            f"const inputValue = {input_json};\n"
            f"const requestValue = {request_json};\n"
            "const $input = { first: () => ({ json: inputValue }) };\n"
            "const lookup = (name) => {\n"
            "  if (name !== 'Validate and build query') throw new Error('Unexpected node lookup');\n"
            "  return { first: () => ({ json: requestValue }) };\n"
            "};\n"
            f"const result = new Function('$input', '$', {json.dumps(code)})($input, lookup);\n"
            "console.log(JSON.stringify(result));\n"
        )
        return subprocess.run(
            [shutil.which("node") or "node", "-"],
            cwd=ROOT,
            check=False,
            capture_output=True,
            text=True,
            input=script,
            timeout=10,
        )

    def test_search_trigger_and_qdrant_node_match_the_webhook_contract(self):
        trigger = self.nodes["Search trigger"]["parameters"]
        search = self.nodes["Search Qdrant"]["parameters"]
        response = self.nodes["Search response"]["parameters"]

        self.assertEqual(trigger["httpMethod"], "POST")
        self.assertEqual(trigger["path"], "entropy-rag-search")
        self.assertEqual(trigger["authentication"], "headerAuth")
        self.assertEqual(search["method"], "POST")
        self.assertTrue(search["url"].endswith("/collections/entropy_knowledge/points/query"))
        self.assertEqual(search["authentication"], "genericCredentialType")
        self.assertEqual(search["genericAuthType"], "httpHeaderAuth")
        self.assertTrue(search["sendBody"])
        self.assertEqual(search["specifyBody"], "json")
        self.assertEqual(search["jsonBody"], "={{ $json.qdrantBody }}")
        self.assertEqual(response["respondWith"], "json")

    def test_query_builder_accepts_both_webhook_input_shapes_and_scopes_results(self):
        if not shutil.which("node"):
            self.fail("Node.js is required to execute the n8n Code node template")

        input_values = (
            {"scope": "career", "question": "  Что важно?  "},
            {"body": {"scope": "career", "question": "  Что важно?  "}},
            {"scope": "entropy_product", "question": "  Цена?  "},
        )
        for input_value in input_values:
            with self.subTest(input_value=input_value):
                completed = self._run_code_node("Validate and build query", input_value)
                self.assertEqual(completed.returncode, 0, completed.stderr)
                item = json.loads(completed.stdout)[0]["json"]
                expected_scope = input_value.get("scope") or input_value["body"]["scope"]
                expected_question = input_value.get("question") or input_value["body"]["question"]
                expected_question = expected_question.strip()
                self.assertEqual(item["scope"], expected_scope)
                self.assertEqual(item["question"], expected_question)
                self.assertEqual(
                    item["qdrantBody"]["query"]["text"],
                    "query: " + expected_question,
                )
                self.assertEqual(
                    item["qdrantBody"]["filter"],
                    {"must": [{"key": "scope", "match": {"value": expected_scope}}]},
                )
                self.assertEqual(item["qdrantBody"]["limit"], 5)
                self.assertTrue(item["qdrantBody"]["with_payload"])

    def test_query_builder_rejects_invalid_scope_blank_and_oversized_questions(self):
        if not shutil.which("node"):
            self.fail("Node.js is required to execute the n8n Code node template")

        invalid_inputs = (
            {"scope": "other", "question": "Question"},
            {"scope": "career", "question": "  "},
            {"scope": "career", "question": "x" * 2001},
        )
        for input_value in invalid_inputs:
            with self.subTest(reason=(input_value["scope"], len(input_value["question"]))):
                completed = self._run_code_node("Validate and build query", input_value)
                self.assertNotEqual(completed.returncode, 0)
                self.assertIn("Error:", completed.stderr)

    def test_result_formatter_preserves_citations_and_returns_empty_list(self):
        if not shutil.which("node"):
            self.fail("Node.js is required to execute the n8n Code node template")

        request = {"scope": "entropy_product", "question": "Тарифы?"}
        point = {
            "score": 0.91,
            "payload": {
                "source_id": "box-concept",
                "title": "Entropy Box",
                "content": "Концепция продукта.",
                "scope": "entropy_product",
                "kind": "drive",
                "source_url": "https://drive.google.com/open?id=abc123",
                "internal_note": "must not be returned",
            },
        }
        completed = self._run_code_node(
            "Format cited results",
            {"result": {"points": [point]}},
            request,
        )
        self.assertEqual(completed.returncode, 0, completed.stderr)
        item = json.loads(completed.stdout)[0]["json"]
        self.assertEqual(item["scope"], "entropy_product")
        self.assertEqual(item["question"], "Тарифы?")
        self.assertEqual(item["results"][0]["source_id"], "box-concept")
        self.assertEqual(item["results"][0]["source_url"], point["payload"]["source_url"])
        self.assertNotIn("internal_note", item["results"][0])

        empty = self._run_code_node(
            "Format cited results",
            {"result": {"points": []}},
            request,
        )
        self.assertEqual(empty.returncode, 0, empty.stderr)
        self.assertEqual(json.loads(empty.stdout)[0]["json"]["results"], [])


if __name__ == "__main__":
    unittest.main()
