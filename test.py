"""
Демо-прогон трёх задач FoodTechAI через OpenRouter (бесплатная модель :free).

☝️ Ключ берётся ИЗ ПЕРЕМЕННОЙ ОКРУЖЕНИЯ, а не хардкодится в коде.
Создайте файл .env (см. .env.example) или задайте переменную окружения:
    export OPENROUTER_API_KEY=sk-or-v1-...
    python3 test.py

Бесплатный ключ без карты: https://openrouter.ai/keys
"""
import os

from dotenv import load_dotenv

from food_ai import FoodTechAI

load_dotenv()
TOKEN = os.getenv("OPENROUTER_API_KEY")
if not TOKEN:
    raise SystemExit(
        "❌ Не найден OPENROUTER_API_KEY. Создайте .env (см. .env.example) "
        "или задайте переменную окружения OPENROUTER_API_KEY."
    )

ai = FoodTechAI(api_key=TOKEN)

print("--- 1. Тест: Красивый пост из черновика ---")
draft = (
    "кароче берем макароны любые грамм 200 варим, паралельно банку тунца "
    "разминаем вилкой с ложкой сметаны и зубчиком чеснока. Смешиваем все "
    "вместе, сверху сыр тертый"
)
post = ai.parse_recipe_post(draft)
print(post.get("title"))
print("Ингредиенты:", post.get("ingredients"))
print("Шаги:", post.get("steps"))

print("\n--- 2. Тест: Что приготовить из остатков ---")
leftovers = ["яйца (3 шт)", "половина помидора", "старый твердый сыр", "кусочек колбасы"]
fridge_idea = ai.fridge_chef(leftovers)
print("Блюдо:", fridge_idea.get("dish_name"))
print("Шаги:", fridge_idea.get("recipe_steps"))

print("\n--- 3. Тест: План питания ---")
menu = ai.generate_weekly_plan("Хочу простое бюджетное меню на одного, без морепродуктов")
print("Список покупок:", menu.get("grocery_list"))
