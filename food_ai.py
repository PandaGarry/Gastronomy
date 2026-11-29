import os
import json
import re
import time
from huggingface_hub import InferenceClient
from huggingface_hub.errors import HfHubHTTPError


class FoodTechAI:
    def __init__(self, api_token: str):
        # Используем одну из лучших открытых моделей с идеальным знанием русского языка
        self.model_name = "Qwen/Qwen2.5-72B-Instruct"
        self.client = InferenceClient(model=self.model_name, token=api_token)

    def _clean_and_parse_json(self, raw_text: str) -> dict:
        """Вспомогательная функция для безопасного извлечения чистого JSON из ответа"""
        try:
            # Убираем обертки вида ```json ... ```
            cleaned = re.sub(r"```json\s*", "", raw_text)
            cleaned = re.sub(r"```\s*", "", cleaned).strip()

            # Находим границы JSON объекта { ... }
            start = cleaned.find("{")
            end = cleaned.rfind("}") + 1
            if start != -1 and end != 0:
                cleaned = cleaned[start:end]

            return json.loads(cleaned)
        except Exception as e:
            return {"error": "Не удалось распарсить JSON", "raw_response": raw_text}

    def _send_request(self, system_prompt: str, user_prompt: str, max_retries=3):
        """Отправка запроса с автоповтором при 'холодном старте' (ошибка 503)"""
        messages = [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": user_prompt}
        ]

        for attempt in range(max_retries):
            try:
                response = self.client.chat_completion(
                    messages=messages,
                    max_tokens=2048,
                    temperature=0.3
                )
                return response.choices[0].message.content.strip()
            except HfHubHTTPError as e:
                # Ошибка 503 означает, что модель загружается на серверах Hugging Face
                if "503" in str(e) and attempt < max_retries - 1:
                    print(f"Модель просыпается... Ждем 10 секунд (попытка {attempt+1}/{max_retries})")
                    time.sleep(10)
                else:
                    raise e

    # --- ЗАДАЧА 1: Разбор рецепта от пользователя в красивый пост ---
    def parse_recipe_post(self, raw_user_text: str) -> dict:
        system_prompt = """
        Ты — шеф-редактор кулинарной соцсети. Пользователь прислал черновик рецепта.
        Оформи его в четкий, структурированный JSON формат на русском языке.
        Не выдумывай нереалистичные шаги, но исправь орфографию и сделай текст аппетитным.

        Верни ответ ИСКЛЮЧИТЕЛЬНО в формате JSON со следующей структурой:
        {
          "title": "Аппетитное название блюда",
          "short_description": "1-2 предложения, пробуждающих аппетит",
          "cooking_time_minutes": число,
          "difficulty": "Легко / Средне / Сложно",
          "servings": число порций,
          "calories_per_serving": число или примерная цифра,
          "ingredients": [
            {"item": "Название продукта", "amount": "Количество с единицами измерения"}
          ],
          "steps": [
            {"step_number": 1, "description": "Подробное действие"}
          ],
          "hashtags": ["#быстро", "#ужин"]
        }
        """
        raw_res = self._send_request(system_prompt, raw_user_text)
        return self._clean_and_parse_json(raw_res)

    # --- ЗАДАЧА 2: Шеф из холодильника (рецепт из остатков) ---
    def fridge_chef(self, available_ingredients: list, basic_pantry=True) -> dict:
        system_prompt = """
        Ты шеф-повар. Пользователь указывает продукты, которые есть у него в холодильнике.
        Предложи ОДНО отличное блюдо, которое можно из них приготовить.
        Базовые вещи (соль, перец, вода, растительное масло) считаются имеющимися по умолчанию.

        Верни ответ ИСКЛЮЧИТЕЛЬНО в формате JSON:
        {
          "dish_name": "Название блюда",
          "why_it_fits": "Почему это блюдо идеально подходит под указанные продукты",
          "used_ingredients": ["ингредиент из списка пользователя"],
          "missing_optional_ingredients": ["что можно докупить для улучшения, если хочется"],
          "recipe_steps": [
            "Шаг 1...",
            "Шаг 2..."
          ]
        }
        """
        user_prompt = f"У меня есть только следующие продукты: {', '.join(available_ingredients)}"
        raw_res = self._send_request(system_prompt, user_prompt)
        return self._clean_and_parse_json(raw_res)

    # --- ЗАДАЧА 3: Меню на неделю + Список покупок ---
    def generate_weekly_plan(self, preferences: str) -> dict:
        system_prompt = """
        Ты профессиональный нутрициолог и составитель рационов.
        Составь план питания на неделю (на 3 ключевых дня для примера, чтобы не превысить лимиты текста: Пн, Ср, Пт).
        Обязательно добавь объединенный список покупок по отделам магазина.

        Верни ответ ИСКЛЮЧИТЕЛЬНО в формате JSON:
        {
          "plan": [
            {
              "day": "Понедельник",
              "breakfast": "Название",
              "lunch": "Название",
              "dinner": "Название"
            }
          ],
          "grocery_list": {
            "Овощи и фрукты": ["позиция 1", "позиция 2"],
            "Мясо и рыба": ["позиция 1"],
            "Бакалея и молочка": ["позиция 1"]
          }
        }
        """
        raw_res = self._send_request(system_prompt, f"Пожелания пользователя: {preferences}")
        return self._clean_and_parse_json(raw_res)
