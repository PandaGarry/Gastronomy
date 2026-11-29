import os
import json
import re
import time
import requests


class _ModelUnavailable(Exception):
    """Модель недоступна на free-уровне (напр. убрана из каталога) — пробуем следующую."""


class FoodTechAI:
    # Бесплатная модель по умолчанию (суффикс :free => $0/токен, без карты).
    # Каталог free на OpenRouter быстро ротируется, поэтому при 404/ошибке модели
    # код автоматически перебирает FALLBACK_MODELS.
    # Актуально на 2026-11-29: qwen/qwen-2.5-7b-instruct:free и meta-llama/llama-3.3-70b-instruct:free
    # и qwen-2.5-72b:free уже стали платными; рабочая бесплатная — nvidia/nemotron-3.5-lightning:free.
    DEFAULT_MODEL = "nvidia/nemotron-3.5-lightning:free"
    FALLBACK_MODELS = [
        "google/gemma-4-26b-a4b-it:free",
        "qwen/qwen-2.5-7b-instruct:free",
    ]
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
        self.active_model = self.model_name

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
        """Запрос к OpenRouter с автоперебором free-моделей и повтором при 429/5xx/сетевых сбоях."""
        url = f"{self.base_url}/chat/completions"
        headers = {
            "Authorization": f"Bearer {self.api_key}",
            "Content-Type": "application/json",
            "HTTP-Referer": "https://github.com/PandaGarry/Gastronomy",
            "X-Title": "Gastronomy FoodTechAI",
        }
        # Пробуем основную модель, затем запасные.
        models = [self.model_name] + [m for m in self.FALLBACK_MODELS if m != self.model_name]

        last_error = None
        for model in models:
            payload = {
                "model": model,
                "messages": [
                    {"role": "system", "content": system_prompt},
                    {"role": "user", "content": user_prompt},
                ],
                "max_tokens": 2048,
                "temperature": 0.3,
            }
            try:
                content = self._try_model(url, headers, payload, max_retries)
                self.active_model = model
                return content
            except _ModelUnavailable as e:
                print(f"⚠️ {model} недоступна на free-уровне ({e}); пробуем следующую")
                last_error = e
                continue
            except Exception as e:
                # auth/rate/network исчерпали попытки для этой модели — пробуем следующую
                last_error = e
                continue

        raise RuntimeError(f"Ни одна модель не ответила. Последняя ошибка: {last_error}")

    def _try_model(self, url, headers, payload, max_retries):
        model = payload["model"]
        last_exc = None
        for attempt in range(max_retries):
            try:
                resp = requests.post(url, headers=headers, json=payload, timeout=60)
            except requests.RequestException as e:
                if attempt < max_retries - 1:
                    wait = 10 * (attempt + 1)
                    print(f"Сетевая ошибка ({model}), повтор {attempt + 1}/{max_retries} через {wait}с")
                    time.sleep(wait)
                    last_exc = e
                    continue
                raise _ModelUnavailable(f"сетевая ошибка: {e}")

            # 429 (rate limit) и 5xx — повторяем.
            if resp.status_code in (429, 503) or 500 <= resp.status_code < 600:
                if attempt < max_retries - 1:
                    wait = 10 * (attempt + 1)
                    print(f"Модель занята ({model}, {resp.status_code})... ждём {wait}с "
                          f"(попытка {attempt + 1}/{max_retries})")
                    time.sleep(wait)
                    last_exc = RuntimeError(f"HTTP {resp.status_code}")
                    continue
                raise _ModelUnavailable(f"HTTP {resp.status_code}: {resp.text[:300]}")

            # 404 / 400 про модель — модель убрали из free, пробуем следующую.
            if resp.status_code in (400, 404):
                body = ""
                try:
                    body = resp.json().get("error", {}).get("message", "")
                except Exception:
                    body = resp.text[:200]
                if "model" in body.lower() or "not found" in body.lower():
                    raise _ModelUnavailable(body or f"HTTP {resp.status_code}")
                raise RuntimeError(f"HTTP {resp.status_code}: {body}")

            resp.raise_for_status()
            data = resp.json()
            content = data["choices"][0]["message"]["content"]
            if content is None:
                raise RuntimeError("Модель вернула пустой ответ (content=None)")
            return content.strip()

        if last_exc:
            raise _ModelUnavailable(str(last_exc))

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
