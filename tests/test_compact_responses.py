"""MEALIE_COMPACT_RESPONSES: recipe write tools return a summary instead of the full record."""

import json
from copy import deepcopy

import pytest
from mcp.server.fastmcp import FastMCP
from mcp.server.fastmcp.exceptions import ToolError

from tools import RecipeResponseOptions, register_all_tools

from conftest import BASE_RECIPE

WRITE_TOOLS = {
    "import_recipe_from_url",
    "create_recipe",
    "update_recipe",
    "add_recipe_note",
    "duplicate_recipe",
    "mark_recipe_last_made",
    "update_recipe_categories_and_tags",
}

SUMMARY_KEYS = {
    "id", "slug", "name", "image", "recipeServings", "categories", "tags", "tools",
    "ingredients", "instructionCount", "notes", "nutrition", "dateUpdated", "compact",
}

SUB_RECIPE = {
    **deepcopy(BASE_RECIPE),
    "id": "44444444-4444-4444-4444-444444444444",
    "name": "Pollo a la plancha",
    "slug": "pollo-a-la-plancha",
    "recipeIngredient": [{"display": "275 g pollo", "note": "", "quantity": 275}],
    "recipeInstructions": [{"text": "Cocinar."}] * 4,
}

FULL_RECIPE = {
    **deepcopy(BASE_RECIPE),
    "image": "abc1",
    "recipeServings": 2.0,
    "recipeCategory": [{"id": "c1", "name": "Carnes blancas", "slug": "carnes-blancas"}],
    "tags": [{"id": "t1", "name": "Comida", "slug": "comida"}],
    "tools": [{"id": "u1", "name": "Sartén", "slug": "sarten"}],
    "recipeIngredient": [
        {"quantity": 1.0, "referencedRecipe": SUB_RECIPE, "note": "receta completa", "display": "1 receta completa"},
        {"quantity": 300.0, "display": "300 g brócoli", "note": "", "food": {"id": "f1", "name": "brócoli"}},
        {"quantity": None, "note": "sal al gusto", "display": ""},
    ],
    "recipeInstructions": [{"text": "Uno."}, {"text": "Dos."}],
    "notes": [{"title": "Foto", "text": "Commons"}, {"title": "", "text": "sin título"}],
    "nutrition": {"calories": "430", "proteinContent": "41", "fatContent": None, "sodiumContent": "5"},
}


def _make_invoke(options):
    from conftest import FakeFetcher

    fetcher = FakeFetcher()
    fetcher.recipe = deepcopy(FULL_RECIPE)
    mcp = FastMCP("test")
    register_all_tools(mcp, fetcher, recipe_options=options)

    async def invoke(tool_name, /, **arguments):
        result = await mcp.call_tool(tool_name, arguments)
        content, structured = result if isinstance(result, tuple) else (result, None)
        if isinstance(structured, dict) and set(structured) == {"result"}:
            return structured["result"]
        if structured is not None:
            return structured
        return json.loads(content[0].text)

    return mcp, fetcher, invoke


@pytest.fixture
def compact():
    return _make_invoke(RecipeResponseOptions(compact=True))


@pytest.fixture
def full():
    return _make_invoke(RecipeResponseOptions(compact=False))


async def test_write_tools_expose_full_response_flag(compact):
    mcp, _, _ = compact
    tools = {tool.name: tool for tool in await mcp.list_tools()}
    for name in WRITE_TOOLS:
        prop = tools[name].inputSchema["properties"]["full_response"]
        assert prop["type"] == "boolean" and prop["default"] is False
        assert "full_response" not in tools[name].inputSchema.get("required", [])
    assert "full_response" not in tools["get_recipe"].inputSchema["properties"]


async def test_default_options_keep_full_recipe(full):
    _, fetcher, invoke = full
    result = await invoke("create_recipe", name="Plato")
    assert "recipeIngredient" in result
    assert result["recipeIngredient"][0]["referencedRecipe"]["slug"] == "pollo-a-la-plancha"
    assert "compact" not in result


async def test_register_without_options_keeps_full_recipe():
    from conftest import FakeFetcher

    fetcher = FakeFetcher()
    mcp = FastMCP("test")
    register_all_tools(mcp, fetcher)
    result = await mcp.call_tool("create_recipe", {"name": "Plato"})
    structured = result[1] if isinstance(result, tuple) else None
    payload = structured.get("result", structured) if isinstance(structured, dict) else None
    if payload is None:
        payload = json.loads(result[0][0].text if isinstance(result, tuple) else result[0].text)
    # The full record (owner ids, dates…) rather than the summary.
    assert "compact" not in payload
    assert payload["userId"] == BASE_RECIPE["userId"]


async def test_create_recipe_compact_summary(compact):
    _, fetcher, invoke = compact
    result = await invoke("create_recipe", name="Plato")
    assert set(result) == SUMMARY_KEYS
    assert result["compact"] is True
    assert result["slug"] == fetcher.created_slug
    assert result["name"] == "Plato"
    assert result["image"] == "abc1"
    assert result["recipeServings"] == 2.0
    assert result["categories"] == ["Carnes blancas"]
    assert result["tags"] == ["Comida"]
    assert result["tools"] == ["Sartén"]
    assert result["ingredients"] == [
        "1 recipe: Pollo a la plancha (pollo-a-la-plancha) - receta completa",
        "300 g brócoli",
        "sal al gusto",
    ]
    assert result["instructionCount"] == 2
    assert result["notes"] == ["Foto", "(untitled)"]
    assert result["nutrition"] == {"calories": "430", "proteinContent": "41"}
    # The sub-recipe's own content is not repeated.
    assert "275 g pollo" not in json.dumps(result)
    # The write itself is unchanged.
    assert [(r["method"], r["url"]) for r in fetcher.requests][:3] == [
        ("POST", "/api/recipes"),
        ("GET", "/api/recipes/test-recipe"),
        ("PUT", "/api/recipes/test-recipe"),
    ]


async def test_full_response_overrides_compact(compact):
    _, _, invoke = compact
    result = await invoke("create_recipe", name="Plato", full_response=True)
    assert "compact" not in result
    assert result["recipeIngredient"][0]["referencedRecipe"]["name"] == "Pollo a la plancha"


async def test_update_recipe_patch_path_compact(compact):
    _, fetcher, invoke = compact
    fetcher.responses["PATCH", "/api/recipes/test-recipe"] = deepcopy(FULL_RECIPE)
    result = await invoke("update_recipe", slug="test-recipe", name="Nuevo")
    assert result["compact"] is True and result["slug"] == "test-recipe"
    assert fetcher.last("PATCH")["json"] == {"name": "Nuevo"}


async def test_update_recipe_content_path_compact(compact):
    _, fetcher, invoke = compact
    fetcher.responses["PUT", "/api/recipes/test-recipe"] = deepcopy(FULL_RECIPE)
    result = await invoke("update_recipe", slug="test-recipe", instructions=["Uno.", "Dos."])
    assert result["compact"] is True
    assert result["instructionCount"] == 2
    sent = fetcher.last("PUT")["json"]
    assert [step["text"] for step in sent["recipeInstructions"]] == ["Uno.", "Dos."]


async def test_categories_and_tags_compact(compact):
    _, fetcher, invoke = compact
    fetcher.responses["PATCH", "/api/recipes/test-recipe"] = deepcopy(FULL_RECIPE)
    result = await invoke(
        "update_recipe_categories_and_tags", slug="test-recipe", category_ids=["c1"]
    )
    assert result["categories"] == ["Carnes blancas"]
    assert set(result) == SUMMARY_KEYS


async def test_add_note_duplicate_last_made_and_import_compact(compact):
    _, fetcher, invoke = compact
    fetcher.responses["PATCH", "/api/recipes/test-recipe"] = deepcopy(FULL_RECIPE)
    fetcher.responses["POST", "/api/recipes/test-recipe/duplicate"] = deepcopy(FULL_RECIPE)
    fetcher.responses["PATCH", "/api/recipes/test-recipe/last-made"] = deepcopy(FULL_RECIPE)
    fetcher.responses["POST", "/api/recipes/create/url"] = "test-recipe"
    results = [
        await invoke("add_recipe_note", slug="test-recipe", text="Nota"),
        await invoke("duplicate_recipe", slug="test-recipe"),
        await invoke("import_recipe_from_url", url="https://example.org/receta"),
    ]
    for result in results:
        assert set(result) == SUMMARY_KEYS


async def test_mark_last_made_compact(compact):
    _, fetcher, invoke = compact
    sent = []

    def fake_last_made(slug, timestamp=None):
        sent.append(slug)
        return deepcopy(FULL_RECIPE)

    fetcher.update_recipe_last_made = fake_last_made
    result = await invoke("mark_recipe_last_made", slug="test-recipe")
    assert sent == ["test-recipe"] and set(result) == SUMMARY_KEYS


async def test_non_recipe_payload_passes_through(compact):
    _, fetcher, invoke = compact
    fetcher.responses["PATCH", "/api/recipes/test-recipe"] = {"detail": "ok"}
    result = await invoke("update_recipe", slug="test-recipe", name="Nuevo")
    assert result == {"detail": "ok"}


async def test_compact_keeps_structured_errors(compact):
    _, fetcher, invoke = compact
    fetcher.fail_on("/api/recipes/test-recipe", 500)
    with pytest.raises(ToolError, match="Error updating recipe"):
        await invoke("update_recipe", slug="test-recipe", name="Nuevo")


async def test_compact_validation_runs_before_requests(compact):
    _, fetcher, invoke = compact
    with pytest.raises(ToolError, match="At least one field"):
        await invoke("update_recipe", slug="test-recipe", full_response=True)
    assert fetcher.requests == []
