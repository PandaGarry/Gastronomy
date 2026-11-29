"""
ЖИВОЙ прогон всех 3 задач FoodTechAI против реальной модели через OpenRouter.

Запускается в GitHub Actions (job `live-tests`) с ключом из secrets.OPENROUTER_API_KEY,
а локально — при наличии переменной окружения OPENROUTER_API_KEY.

Проверяет не только что код не падает, но и что модель вернула
корректную структуру (title/ingredients/steps, dish_name/recipe_steps, plan/grocery_list).
"""
import os
import sys

from food_ai import FoodTechAI


def expect(condition, message):
    if not condition:
        raise AssertionError(message)


def main():
    if not os.getenv("OPENROUTER_API_KEY"):
        print("❌ OPENROUTER_API_KEY не задан. Добавьте секрет в GitHub Actions "
              "или переменную окружения и повторите.")
        sys.exit(1)

    ai = FoodTechAI()  # ключ/модель/endpoint берутся из окружения
    print(f"Модель: {ai.model_name} (endpoint={ai.base_url})\n")

    print("--- 1. parse_recipe_post (черновик -> пост) ---")
    post = ai.parse_recipe_post(
        "кароче берем макароны любые грамм 200 варим, паралельно банку тунца "
        "разминаем вилкой с ложкой сметаны и зубчиком чеснока. Смешиваем все "
        "вместе, сверху сыр тертый"
    )
    if "error" in post:
        raise AssertionError(f"Задача 1 вернула ошибку парсинга: {post}")
    expect(post.get("title"), "Задача 1: нет title")
    expect(isinstance(post.get("ingredients"), list) and post["ingredients"],
           "Задача 1: нет ingredients")
    expect(isinstance(post.get("steps"), list) and post["steps"],
           "Задача 1: нет steps")
    print("  title:", post["title"])
    print("  ingredients:", post["ingredients"])
    print("  steps[0]:", post["steps"][0])

    print("\n--- 2. fridge_chef (что из остатков) ---")
    fridge = ai.fridge_chef(
        ["яйца (3 шт)", "половина помидора", "старый твердый сыр", "кусочек колбасы"]
    )
    if "error" in fridge:
        raise AssertionError(f"Задача 2 вернула ошибку парсинга: {fridge}")
    expect(fridge.get("dish_name"), "Задача 2: нет dish_name")
    expect(isinstance(fridge.get("recipe_steps"), list) and fridge["recipe_steps"],
           "Задача 2: нет recipe_steps")
    print("  dish:", fridge["dish_name"])
    print("  steps:", fridge["recipe_steps"])

    print("\n--- 3. generate_weekly_plan (меню + список) ---")
    menu = ai.generate_weekly_plan("Хочу простое бюджетное меню на одного, без морепродуктов")
    if "error" in menu:
        raise AssertionError(f"Задача 3 вернула ошибку парсинга: {menu}")
    expect(isinstance(menu.get("plan"), list) and menu["plan"], "Задача 3: нет plan")
    expect(isinstance(menu.get("grocery_list"), dict) and menu["grocery_list"],
           "Задача 3: нет grocery_list")
    print("  days:", [p.get("day") for p in menu["plan"]])
    print("  grocery sections:", list(menu["grocery_list"].keys()))

    print(f"\n✅ ВСЕ 3 ЗАДАЧИ ОТРАБОТАЛИ НА РЕАЛЬНОЙ МОДЕЛИ {ai.active_model}")


if __name__ == "__main__":
    main()
