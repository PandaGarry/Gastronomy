"""
Офлайн-тесты для food_ai.py (теперь поверх OpenRouter OpenAI-совместимого API).

Живые вызовы OpenRouter здесь НЕ делаются (нужен ключ + сеть). Вместо этого
requests.post подменяется моком, а ответы API имитируются. Реально проверяется
вся логика парсинга JSON, все 3 задачи и механизм повтора при 429/5xx/сетевых сбоях.

Запуск:  python3 -m unittest test_food_ai -v
        или  python3 test_food_ai.py
"""
import json
import time
import unittest
from unittest import mock

import requests

import food_ai


# --- Хелперы для имитации ответов OpenRouter ---

def make_response(content, status: int = 200):
    """Имитирует ответ requests: .status_code, .json(), .raise_for_status()."""
    m = mock.MagicMock()
    m.status_code = status
    m.json.return_value = {"choices": [{"message": {"content": content}}]}
    if status >= 400:
        m.raise_for_status.side_effect = requests.HTTPError(f"HTTP {status}")
    return m


# --- 1. Чистый парсинг JSON (самая багоопасная часть) ---

class TestCleanAndParseJson(unittest.TestCase):
    def setUp(self):
        self.ai = food_ai.FoodTechAI(api_key="dummy-key")

    def test_clean_json(self):
        raw = '{"title": "Паста", "steps": []}'
        self.assertEqual(self.ai._clean_and_parse_json(raw), {"title": "Паста", "steps": []})

    def test_fenced_json(self):
        raw = '```json\n{"title": "Паста"}\n```'
        self.assertEqual(self.ai._clean_and_parse_json(raw), {"title": "Паста"})

    def test_fenced_with_prose(self):
        raw = 'Вот рецепт:\n```json\n{"title": "Борщ", "servings": 4}\n```\nПриятного аппетита!'
        self.assertEqual(self.ai._clean_and_parse_json(raw), {"title": "Борщ", "servings": 4})

    def test_nested_objects_and_arrays(self):
        raw = '```json\n{"a": {"b": {"c": 1}}, "list": [1, 2, 3]}\n```'
        self.assertEqual(
            self.ai._clean_and_parse_json(raw),
            {"a": {"b": {"c": 1}}, "list": [1, 2, 3]},
        )

    def test_unclosed_fence_with_trailing_text(self):
        raw = 'Конечно!\n{"title": "Суп", "calories_per_serving": 250} Спасибо за вопрос!'
        self.assertEqual(
            self.ai._clean_and_parse_json(raw),
            {"title": "Суп", "calories_per_serving": 250},
        )

    def test_invalid_json_returns_error_dict(self):
        raw = "это вообще не json"
        result = self.ai._clean_and_parse_json(raw)
        self.assertIn("error", result)
        self.assertIn("raw_response", result)

    def test_model_name_is_set(self):
        self.assertEqual(self.ai.model_name, "nvidia/nemotron-3.5-lightning:free")


# --- 2. Три задачи (requests.post подменён моком) ---

class TestTaskMethods(unittest.TestCase):
    RECIPE_JSON = json.dumps({
        "title": "Паста с тунцом",
        "short_description": "Быстрый ужин из банки тунца",
        "cooking_time_minutes": 15,
        "difficulty": "Легко",
        "servings": 2,
        "calories_per_serving": 480,
        "ingredients": [{"item": "Макароны", "amount": "200 г"}],
        "steps": [{"step_number": 1, "description": "Отварить макароны"}],
        "hashtags": ["#быстро", "#ужин"],
    })

    def setUp(self):
        patcher = mock.patch("food_ai.requests.post")
        self.mock_post = patcher.start()
        self.addCleanup(patcher.stop)
        self.ai = food_ai.FoodTechAI(api_key="dummy-key")

    def test_parse_recipe_post(self):
        self.mock_post.return_value = make_response("```json\n" + self.RECIPE_JSON + "\n```")
        result = self.ai.parse_recipe_post("кароче берем макароны любые грамм 200 варим...")
        self.assertEqual(result["title"], "Паста с тунцом")
        self.assertEqual(len(result["ingredients"]), 1)
        self.assertEqual(result["steps"][0]["step_number"], 1)
        self.assertTrue(self.mock_post.called)
        # убедимся, что ушёл правильный model и url
        call = self.mock_post.call_args
        self.assertEqual(call.kwargs["json"]["model"], self.ai.model_name)
        self.assertTrue(call.args[0].endswith("/chat/completions"))

    def test_fridge_chef(self):
        body = json.dumps({
            "dish_name": "Яичница с колбасой и сыром",
            "why_it_fits": "Есть яйца, сыр и колбаса",
            "used_ingredients": ["яйца (3 шт)", "кусочек колбасы", "старый твердый сыр"],
            "missing_optional_ingredients": ["лук", "зелень"],
            "recipe_steps": ["Взбить яйца", "Обжарить с колбасой и сыром"],
        })
        self.mock_post.return_value = make_response(body)
        result = self.ai.fridge_chef(
            ["яйца (3 шт)", "половина помидора", "старый твердый сыр", "кусочек колбасы"]
        )
        self.assertEqual(result["dish_name"], "Яичница с колбасой и сыром")
        self.assertIn("яйца (3 шт)", result["used_ingredients"])

    def test_generate_weekly_plan(self):
        body = json.dumps({
            "plan": [{"day": "Понедельник", "breakfast": "Овсянка", "lunch": "Суп", "dinner": "Паста"}],
            "grocery_list": {
                "Овощи и фрукты": ["помидоры"],
                "Мясо и рыба": ["курица"],
                "Бакалея и молочка": ["молоко"],
            },
        })
        self.mock_post.return_value = make_response(body)
        result = self.ai.generate_weekly_plan("бюджетное меню на одного")
        self.assertEqual(len(result["plan"]), 1)
        self.assertIn("Овощи и фрукты", result["grocery_list"])


# --- 3. Логика повтора при 429/5xx/сетевых сбоях ---

class TestRetryLogic(unittest.TestCase):
    def setUp(self):
        sleep_patcher = mock.patch("food_ai.time.sleep", lambda *a, **k: None)  # не ждём 10с
        sleep_patcher.start()
        self.addCleanup(sleep_patcher.stop)

        post_patcher = mock.patch("food_ai.requests.post")
        self.mock_post = post_patcher.start()
        self.addCleanup(post_patcher.stop)

        self.ai = food_ai.FoodTechAI(api_key="dummy-key")
        # изолируем тесты повтора от перебора запасных моделей
        self.ai.FALLBACK_MODELS = []

    def test_retries_on_503_then_succeeds(self):
        body = json.dumps({"title": "Ок"})
        self.mock_post.side_effect = [make_response(None, 503), make_response(body)]
        result = self.ai.parse_recipe_post("тест")
        self.assertEqual(result, {"title": "Ок"})
        self.assertEqual(self.mock_post.call_count, 2)

    def test_raises_after_max_retries(self):
        self.mock_post.return_value = make_response(None, 503)  # всегда 503
        with self.assertRaises(RuntimeError):
            self.ai.parse_recipe_post("тест")
        self.assertEqual(self.mock_post.call_count, 4)  # max_retries=4

    def test_no_retry_on_400(self):
        self.mock_post.return_value = make_response(None, 400)  # не ретраим 4xx
        with self.assertRaises(RuntimeError):
            self.ai.parse_recipe_post("тест")
        self.assertEqual(self.mock_post.call_count, 1)

    def test_network_error_is_retried(self):
        body = json.dumps({"title": "Ок"})
        self.mock_post.side_effect = [
            requests.ConnectionError("conn reset"),
            make_response(body),
        ]
        result = self.ai.parse_recipe_post("тест")
        self.assertEqual(result, {"title": "Ок"})
        self.assertEqual(self.mock_post.call_count, 2)

    def test_none_content_raises_clear_error(self):
        # Пустой ответ (content=None) даёт понятную ошибку, без повторов.
        self.mock_post.return_value = make_response(None, 200)
        with self.assertRaises(RuntimeError):
            self.ai.parse_recipe_post("тест")
        self.assertEqual(self.mock_post.call_count, 1)


if __name__ == "__main__":
    unittest.main(verbosity=2)
