"""
Демо-прогон трёх задач FoodTechAI.

☝️ Токен берётся ИЗ ПЕРЕМЕННОЙ ОКРУЖЕНИЯ, а не хардкодится в коде.
Создайте файл .env (см. .env.example) или задайте переменную:
    export HF_API_TOKEN=hf_...
    python3 test.py

Живые вызовы требуют доступа к huggingface.co и валидного токена.
"""
import os

from dotenv import load_dotenv

from food_ai import FoodTechAI

load_dotenv()
TOKEN = os.getenv("HF_API_TOKEN")
if not TOKEN:
    raise SystemExit(
        "❌ Не найден HF_API_TOKEN. Создайте .env (см. .env.example) "
        "или задайте переменную окружения HF_API_TOKEN."
    )

ai = FoodTechAI(api_token=TOKEN)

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
