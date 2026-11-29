"""
Офлайн-тесты для food_ai.py.

Живые вызовы Hugging Face здесь НЕ делаются (нужен токен + доступ к huggingface.co).
Вместо этого InferenceClient подменяется моком (unittest.mock), а поведение API
имитируется фейковыми ответами. Реально проверяется вся логика парсинга JSON,
все 3 задачи и механизм повтора при ошибке 503.

Запуск:  python3 -m unittest test_food_ai -v
        или  python3 test_food_ai.py
"""
import json
import time
import unittest
from unittest import mock

from huggingface_hub.errors import HfHubHTTPError

import food_ai


# --- Хелперы для имитации ответов Hugging Face ---

def make_response(content):
    """Имитирует ChatCompletionOutput: response.choices[0].message.content."""
    msg = type("Msg", (), {"content": content})()
    choice = type("Choice", (), {"message": msg})()
    return type("Resp", (), {"choices": [choice]})()


def make_503_error():
    """Имитирует HfHubHTTPError со статусом 503 (модель «просыпается»)."""
    fake_resp = type(
        "RawResp",
        (),
        {"headers": {}, "request": None, "status_code": 503, "text": "Service Unavailable"},
    )()
    return HfHubHTTPError("503 Service Unavailable", response=fake_resp)


# --- 1. Чистый парсинг JSON (самая багоопасная часть) ---

class TestCleanAndParseJson(unittest.TestCase):
    def setUp(self):
        self.ai = food_ai.FoodTechAI(api_token="dummy-token")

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
        # Модель забыла закрывающий ```, но JSON целый и есть текст после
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
        self.assertEqual(self.ai.model_name, "Qwen/Qwen2.5-72B-Instruct")


# --- 2. Три задачи (InferenceClient подменён моком) ---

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
        # Патч активируем ДО создания клиента, иначе FoodTechAI возьмёт реальный класс
        patcher = mock.patch("food_ai.InferenceClient")
        self.mock_ic = patcher.start()
        self.addCleanup(patcher.stop)
        self.ai = food_ai.FoodTechAI(api_token="dummy-token")

    def test_parse_recipe_post(self):
        instance = self.mock_ic.return_value
        instance.chat_completion.return_value = make_response("```json\n" + self.RECIPE_JSON + "\n```")
        result = self.ai.parse_recipe_post("кароче берем макароны любые грамм 200 варим...")
        self.assertEqual(result["title"], "Паста с тунцом")
        self.assertEqual(len(result["ingredients"]), 1)
        self.assertEqual(result["steps"][0]["step_number"], 1)
        self.assertTrue(instance.chat_completion.called)

    def test_fridge_chef(self):
        instance = self.mock_ic.return_value
        body = json.dumps({
            "dish_name": "Яичница с колбасой и сыром",
            "why_it_fits": "Есть яйца, сыр и колбаса",
            "used_ingredients": ["яйца (3 шт)", "кусочек колбасы", "старый твердый сыр"],
            "missing_optional_ingredients": ["лук", "зелень"],
            "recipe_steps": ["Взбить яйца", "Обжарить с колбасой и сыром"],
        })
        instance.chat_completion.return_value = make_response(body)
        result = self.ai.fridge_chef(
            ["яйца (3 шт)", "половина помидора", "старый твердый сыр", "кусочек колбасы"]
        )
        self.assertEqual(result["dish_name"], "Яичница с колбасой и сыром")
        self.assertIn("яйца (3 шт)", result["used_ingredients"])

    def test_generate_weekly_plan(self):
        instance = self.mock_ic.return_value
        body = json.dumps({
            "plan": [{"day": "Понедельник", "breakfast": "Овсянка", "lunch": "Суп", "dinner": "Паста"}],
            "grocery_list": {
                "Овощи и фрукты": ["помидоры"],
                "Мясо и рыба": ["курица"],
                "Бакалея и молочка": ["молоко"],
            },
        })
        instance.chat_completion.return_value = make_response(body)
        result = self.ai.generate_weekly_plan("бюджетное меню на одного")
        self.assertEqual(len(result["plan"]), 1)
        self.assertIn("Овощи и фрукты", result["grocery_list"])


# --- 3. Логика повтора при 503 ---

class TestRetryLogic(unittest.TestCase):
    def setUp(self):
        sleep_patcher = mock.patch("food_ai.time.sleep", lambda *a, **k: None)  # не ждём 10с
        sleep_patcher.start()
        self.addCleanup(sleep_patcher.stop)

        ic_patcher = mock.patch("food_ai.InferenceClient")
        self.mock_ic = ic_patcher.start()
        self.addCleanup(ic_patcher.stop)

        self.ai = food_ai.FoodTechAI(api_token="dummy-token")

    def test_retries_on_503_then_succeeds(self):
        instance = self.mock_ic.return_value
        body = json.dumps({"title": "Ок"})
        instance.chat_completion.side_effect = [make_503_error(), make_response(body)]
        result = self.ai.parse_recipe_post("тест")
        self.assertEqual(result, {"title": "Ок"})
        self.assertEqual(instance.chat_completion.call_count, 2)

    def test_raises_after_max_retries(self):
        instance = self.mock_ic.return_value
        instance.chat_completion.side_effect = make_503_error()
        with self.assertRaises(HfHubHTTPError):
            self.ai.parse_recipe_post("тест")
        self.assertEqual(instance.chat_completion.call_count, 3)

    def test_no_retry_on_other_error(self):
        instance = self.mock_ic.return_value
        instance.chat_completion.side_effect = ValueError("boom")
        with self.assertRaises(ValueError):
            self.ai.parse_recipe_post("тест")
        self.assertEqual(instance.chat_completion.call_count, 1)

    def test_none_content_escapes_unhandled(self):
        # БАГ: если модель вернула content=None, .strip() бросит AttributeError,
        # который НЕ ловится как HfHubHTTPError и НЕ конвертируется в {"error": ...}.
        instance = self.mock_ic.return_value
        instance.chat_completion.return_value = make_response(None)
        with self.assertRaises(AttributeError):
            self.ai.parse_recipe_post("тест")


if __name__ == "__main__":
    unittest.main(verbosity=2)
