import os
import json
import re
import time
import requests


class FoodTechAI:
    # Бесплатная модель на OpenRouter (суффикс :free => $0/токен, без карты).
    # 7B — быстрая и стабильная для демо; при желании смени на
    # "qwen/qwen-2.5-72b-instruct:free" через переменную OPENROUTER_MODEL.
    DEFAULT_MODEL = "qwen/qwen-2.5-7b-instruct:free"
    DEFAULT_BASE_URL = "https://openrouter.ai/api/v1"

    def __init__(
        self,
        api_key: str | None = None,
        model_name: str | None = None,
        base_url: str | None = None,
    ):
        self.api_key = api_key or os.getenv("OPENROUTER_API_KEY")
        if not self.api_key:
            raise ValueError(
                "OPENROUTER_API_KEY не задан: передайте api_key явно или задайте "
                "переменную окружения OPENROUTER_API_KEY (см. .env.example)."
            )
        self.model_name = model_name or os.getenv("OPENROUTER_MODEL") or self.DEFAULT_MODEL
        self.base_url = (base_url or os.getenv("OPENROUTER_BASE_URL") or self.DEFAULT_BASE_URL).rstrip("/")

    def _clean_and_parse_json(self, raw_text: str) -> dict:
        """Безопасное извлечение чистого JSON из ответа (модели оборачивают в ```json)."""
        try:
            cleaned = re.sub(r"```json\s*", "", raw_text)
            cleaned = re.sub(r"```\s*", "", cleaned).strip()

            start = cleaned.find("{")
            end = cleaned.rfind("}") + 1
            if start != -1 and end != 0:
                cleaned = cleaned[start:end]

            return json.loads(cleaned)
        except Exception:
            return {"error": "Не удалось распарсить JSON", "raw_response": raw_text}

    def _send_request(self, system_prompt: str, user_prompt: str, max_retries: int = 4):
        """Запрос к OpenRouter (OpenAI-совместимый API) с повтором при 429/5xx/сетевых сбоях."""
        url = f"{self.base_url}/chat/completions"
        headers = {
            "Authorization": f"Bearer {self.api_key}",
            "Content-Type": "application/json",
            "HTTP-Referer": "https://github.com/PandaGarry/Gastronomy",
            "X-Title": "Gastronomy FoodTechAI",
        }
        payload = {
            "model": self.model_name,
            "messages": [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_prompt},
            ],
            "max_tokens": 2048,
            "temperature": 0.3,
        }

        last_exc = None
        for attempt in range(max_retries):
            try:
                resp = requests.post(url, headers=headers, json=payload, timeout=60)
            except requests.RequestException as e:
                # Сетевой сбой (таймаут, DNS, обрыв) — повторяем.
                if attempt < max_retries - 1:
                    wait = 10 * (attempt + 1)
                    print(f"Сетевая ошибка, повтор {attempt + 1}/{max_retries} через {wait}с")
                    time.sleep(wait)
                    last_exc = e
                    continue
                raise

            # 429 (rate limit) и 5xx (холодный старт/перегрузка) — повторяем.
            if resp.status_code in (429, 503) or 500 <= resp.status_code < 600:
                if attempt < max_retries - 1:
                    wait = 10 * (attempt + 1)
                    print(
                        f"Модель занята ({resp.status_code})... ждём {wait}с "
                        f"(попытка {attempt + 1}/{max_retries})"
                    )
                    time.sleep(wait)
                    last_exc = RuntimeError(f"HTTP {resp.status_code}")
                    continue
                resp.raise_for_status()  # поднимет HTTPError на последней попытке

            # Прочие 4xx (400/401/403/404) — не повторяем, сразу ошибка.
            resp.raise_for_status()

            data = resp.json()
            content = data["choices"][0]["message"]["content"]
            if content is None:
                raise RuntimeError("Модель вернула пустой ответ (content=None)")
            return content.strip()

        if last_exc:
            raise last_exc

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
    def fridge_chef(self, available_ingredients: list, basic_pantry: bool = True) -> dict:
        pantry_note = (
            "Базовые вещи (соль, перец, вода, растительное масло) считаются имеющимися по умолчанию."
            if basic_pantry
            else "НЕ считай соль, перец, воду и масло имеющимися — используй ТОЛЬКО перечисленные продукты."
        )
        system_prompt = f"""
        Ты шеф-повар. Пользователь указывает продукты, которые есть у него в холодильнике.
        Предложи ОДНО отличное блюдо, которое можно из них приготовить.
        {pantry_note}

        Верни ответ ИСКЛЮЧИТЕЛЬНО в формате JSON:
        {{
          "dish_name": "Название блюда",
          "why_it_fits": "Почему это блюдо идеально подходит под указанные продукты",
          "used_ingredients": ["ингредиент из списка пользователя"],
          "missing_optional_ingredients": ["что можно докупить для улучшения, если хочется"],
          "recipe_steps": [
            "Шаг 1...",
            "Шаг 2..."
          ]
        }}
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
