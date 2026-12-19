from __future__ import annotations

# Flat key -> template table. `t(key, lang, **kwargs)` falls back RU -> key,
# so a missing translation never crashes the bot.


class _SafeDict(dict):
    def __missing__(self, key: str) -> str:
        return "{" + key + "}"


RU: dict[str, str] = {
    # --- static texts
    "welcome": (
        "Привет! Я помогу записать еду и посчитать КБЖУ за день.\n\n"
        "Напиши продукт и вес: <b>гречка варёная 180 г</b>. Несколько сразу: <b>2 яйца, хлеб и чай с молоком</b>.\n"
        "Понимаю порции: <b>один батончик</b>, <b>стакан сока</b>, <b>кусок пиццы</b>. Штрихкод — цифрами или фото.\n"
        "Можно указать приём пищи: <b>обед: гречка</b>.\n\n"
        "Не знаешь свою цель калорий? Напиши /setup — рассчитаю по твоим данным.\n"
        "Кнопки снизу: 📊 итог дня, 💧 вода, 🔥 статистика, ✏️ повтор вчера, ❓ помощь, ⚙️ ещё."
    ),
    "help": (
        "Как пользоваться:\n"
        "• Продукт и вес: <b>банан 120 г</b>; несколько сразу: <b>2 яйца, хлеб и чай с молоком</b>.\n"
        "• Приём пищи: <b>завтрак: овсянка</b>, <b>обед: гречка</b> — иначе определю по времени.\n"
        "• Порции: <b>один батончик</b>, <b>стакан сока</b>, <b>кусок пиццы</b>, <b>тарелка супа</b>.\n"
        "• Исправить вес последней записи: <b>не 100, а 130 грамм</b>.\n\n"
        "<b>Дневник</b>\n"
        "/today — итог дня: приёмы пищи, прогресс к цели, вода, стрик\n"
        "/day [дата] — прошлый день · /add дата продукт — запись задним числом\n"
        "/delete 2 — удалить запись №2 · /edit 2 150 — исправить её вес\n"
        "/undo — удалить последнюю запись\n"
        "/reset — удалить все записи еды, с подтверждением; /reset all — полный сброс дневника\n"
        "/card — красивая картинка-итог для сторис\n"
        "/chart — график калорий за 14 дней\n"
        "/myfood add <название> <ккал> <б> <ж> <у> — свои продукты (на 100 г)\n"
        "/kcal 350 — съел примерно на 350 ккал (без состава)\n"
        "/trend банан — история продукта в дневнике\n"
        "/move 2 2026-12-17 — перенести запись №2 на другую дату\n"
        "/goalweight 72 [дата] — цель по весу и прогноз достижения\n"
        "/stats — неделя или месяц: среднее, график, стрик, вес, достижения 🏅\n"
        "/weight 75.5 — записать вес тела\n"
        "/water — +1 стакан; /water 5 — установить; /waterlimit 10 — своя норма\n"
        "/repeat — повторить вчерашний день\n"
        "/recipe save <название> — создать рецепт; /recipe <название> — съесть порцию\n"
        "/export — CSV для Excel · /import — вернуть CSV обратно\n"
        "/backup — все данные в JSON-файле · /backup auto on — присылать по воскресеньям\n\n"
        "<b>Настройки</b>\n"
        "/setup — рассчитать цель калорий по росту, весу и активности\n"
        "/target 2000 120 70 220 — цель вручную: ккал, белки, жиры, углеводы\n"
        "/reminder 21:00 — вечернее напоминание; /waterreminder 13:00 — напоминание о воде\n"
        "/report on|off — недельный отчёт · /lang en — язык (English)\n"
        "/timezone Asia/Novosibirsk — часовой пояс\n"
        "/breakfast — обычный завтрак (save / clear) · /frequent — частые продукты\n\n"
        "Бот работает и в режиме инлайн: напиши <b>@ваш_бот банан 100</b> в любом чате.\n"
        "Данные приблизительные и не заменяют этикетку продукта или медицинскую рекомендацию."
    ),
    "recipe_help": (
        "Рецепты — большие блюда из нескольких ингредиентов:\n"
        "• <b>/recipe save мой борщ</b> — потом пришли состав: «свёкла 200 г, картошка 150 г»\n"
        "• <b>/recipe список</b> — что сохранено\n"
        "• <b>/recipe мой борщ</b> — съесть порцию; <b>/recipe мой борщ 2</b> — две\n"
        "• <b>/recipe delete мой борщ</b> — удалить · <b>/recipe cancel</b> — отменить создание"
    ),
    # --- buttons / keyboard
    "btn.today": "📊 Итог дня",
    "btn.water": "💧 Вода",
    "btn.stats": "🔥 Статистика",
    "btn.repeat": "✏️ Повторить вчера",
    "btn.help": "❓ Помощь",
    "btn.plus1": "💧 +1",
    "btn.minus1": "💧 −1",
    "btn.cancel": "Отмена",
    "btn.no": "❌ Нет",
    "btn.apply": "✅ Применить",
    # --- generic
    "error.generic": "Что-то пошло не так. Попробуй ещё раз чуть позже.",
    "error.no_entries_today": "Сегодня пока нечего удалять.",
    "error.no_records": "Пока нет данных — запиши что-нибудь, и я начну считать.",
    "error.no_export": "Пока нечего выгружать — сначала запиши что-нибудь.",
    "error.not_found_number": "Нет записи с номером {index}. Посмотри список: /today",
    "error.grams_positive": "Вес должен быть положительным числом, например /edit 2 150.",
    "error.weight_range": "Вес должен быть от 20 до 300 кг, например /weight 75.5",
    "error.food_not_found": (
        "Не нашёл продукт с полными данными КБЖУ. Попробуй уточнить название или отправить штрихкод.\n"
        "Например: «творог 5% 150 г»."
    ),
    "error.food_not_found_short": "Не нашёл: «{query}». Попробуй уточнить название или отправить штрихкод.",
    "error.empty_text": "Напиши название продукта, например: гречка варёная 180 г. Можно несколько сразу: «2 яйца, хлеб и чай с молоком».",
    "error.barcode_not_found": "Не нашёл этот штрихкод или у продукта нет полного КБЖУ в каталоге. Попробуй поискать по названию.",
    "error.barcode_unreadable": "Не удалось прочитать штрихкод. Пришли чёткое фото прямо сверху или отправь цифры под штрихкодом текстом.",
    "error.barcode_read_no_product": "Штрихкод {code} прочитан, но продукт не найден в каталоге или у него нет полного КБЖУ.",
    "error.pick_expired": "Эта карточка уже устарела. Отправь продукт ещё раз.",
    "error.pick_failed": "Не удалось выбрать продукт. Попробуй поискать ещё раз.",
    "error.zone_not_found": "Не нашёл такую зону IANA. Пример: Asia/Novosibirsk или Europe/Moscow.",
    "error.target_format": "Формат: /target калории белки жиры углеводы\nНапример: /target 2000 120 70 220",
    "error.target_numbers": "Укажи четыре положительных числа: ккал, белки, жиры, углеводы.",
    "error.reminder_format": "Укажи время в формате ЧЧ:ММ, например /reminder 21:00, или /reminder off.",
    "error.water_format": "Формат: /water (+1 стакан), /water 5 (установить), /water сброс.",
    "error.water_range": "Укажи количество стаканов от 0 до 50.",
    "error.waterlimit_format": "Норма должна быть от 1 до 30 стаканов.",
    "error.delete_format": "Формат: /delete 2 — удалить запись №2 из списка /today.",
    "error.edit_format": "Формат: /edit 2 150 — запись №2 изменить на 150 г.\nНомера смотри в /today.",
    "error.download_failed": "Не удалось скачать файл. Попробуй отправить его ещё раз.",
    "error.recipe_unknown": "Рецепт «{name}» не найден. Посмотреть: /recipe список",
    "error.recipe_name_needed": "Укажи название: /recipe save мой борщ",
    "error.recipe_portions": "Число порций — от 1 до 20.",
    "error.repeat_nothing": "Вчера нечего повторять — записей нет.",
    "error.repeat_expired": "Это предложение устарело. Напиши /repeat ещё раз.",
    "error.cancelled": "Поиск отменён.",
    "error.repeat_cancelled": "Повтор отменён.",
    "error.recipe_cancelled": "Создание рецепта отменено.",
    "error.nothing_to_cancel": "Сейчас ничего не создаётся.",
    "error.forgot_food": "«{name}» не найдено в дневнике",
    "error.nothing_correct": "Сегодня пока нет записей — нечего исправлять.",
    "error.setup_bad_age": "Возраст — целое число от 10 до 100.",
    "error.setup_bad_height": "Рост — число от 100 до 250 см.",
    "error.setup_bad_weight": "Вес — число от 20 до 300 кг.",
    "error.rate_limit": "Слишком много запросов к каталогу — подожди минуту и повтори.",
    "error.waterreminder_format": "Формат: /waterreminder 13:00 [16:00] или /waterreminder off.",
    "ok.reset_ask": "🗑 Что удалить?\n"
    "• «Все записи» — вся еда за всё время\n"
    "• «Полный сброс» — еда, вода, вес, рецепты, достижения и память продуктов\n\n"
    "Профиль, цели, язык и настройки останутся.",
    "ok.reset_done": "🗑 Удалено записей еды: {n}.\nПрофиль, цели и настройки сохранены.",
    "ok.reset_done_all": "🗑 Полный сброс: еда {food}, вода {water}, вес {weight}, рецепты {recipes}, память {aliases}.\n"
    "Профиль, цели и настройки сохранены.",
    "ok.reset_cancelled": "Отменено — ничего не удалял.",
    "btn.reset": "🗑 Все записи",
    "btn.reset_all": "⚠️ Полный сброс",
    "btn.undo": "↩️ Отменить последнюю",
    "ok.undone": "↩️ Удалил: {name}, {grams} г.\nИтог: /today",
    "ok.undone_batch": "↩️ Удалил записанное: {n} поз.\nИтог: /today",
    "ok.undo_expired": "Это уже отменено.",
    "ok.more_title": "⚙️ Быстрые команды — нажми нужную:",
    "ok.more_closed": "Меню закрыто. Открыть: кнопка «Ещё» или /help.",
    "btn.more": "⚙️ Ещё",
    "btn.close": "❌ Закрыть",
    "btn.undo_batch": "↩️ Отменить всё",
    "btn.menu_setup": "🧮 Цель · /setup",
    "btn.menu_chart": "📈 График · /chart",
    "btn.menu_reset": "🗑 Сброс · /reset",
    "btn.menu_lang": "🌐 Язык · /lang",
    "btn.menu_backup": "💾 Бэкап · /backup",
    "btn.menu_export": "📤 Экспорт · /export",
    "btn.menu_card": "🖼 Карточка · /card",
    "fmt.chart_title": "📈 Калории · {days} дней",
    "fmt.chart_target": "Цель {n}",
    # --- custom foods
    "ok.myfood_added": "✅ Мой продукт: {name} — {kcal} ккал/100 г (Б {protein} · Ж {fat} · У {carbs})",
    "error.myfood_exists": "Такой продукт уже есть в твоём списке: {name}",
    "ok.myfood_list": "🧾 Мои продукты:",
    "ok.myfood_list_item": "• {name} — {kcal} ккал/100 г (Б {protein} · Ж {fat} · У {carbs})",
    "ok.myfood_empty": "Пока нет своих продуктов. Добавь:\n/myfood add борщ 95 5 7 12 (значения на 100 г)",
    "ok.myfood_deleted": "🗑 Удалил свой продукт: {name}",
    "error.myfood_format": "Формат: /myfood add <название> <ккал> <б> <ж> <у> — значения на 100 г\n/myfood list · /myfood del <название>",
    "error.myfood_not_found": "Не нашёл среди своих: {name}",
    # --- quick calories / trend / move / goal weight
    "ok.kcal_logged": "⚡ Записал примерно {kcal} ккал: {name}\n{status}",
    "ok.kcal_default_name": "Калории (оценка)",
    "error.kcal_format": "Формат: /kcal 350 [название]",
    "fmt.trend_title": "📈 {name}: {count} записей",
    "fmt.trend_avg": "Средняя порция: {grams} г · {kcal} ккал",
    "fmt.trend_recent": "Последние:",
    "fmt.trend_item": "• {date} — {grams} г · {kcal} ккал",
    "error.trend_empty": "Нет записей по «{name}».",
    "error.trend_usage": "Формат: /trend банан",
    "ok.moved": "📅 Перенёс: {name} → {date}",
    "error.move_format": "Формат: /move 2 2026-12-17 — перенести запись №2 на эту дату.",
    "ok.goalweight_set": "⚖️ Цель по весу: {weight} кг{deadline}",
    "ok.goalweight_cleared": "Цель по весу снята.",
    "error.goalweight_format": "Формат: /goalweight 72 [2026-06-01] · /goalweight off",
    "fmt.fc_loss": "📉 До цели {delta} кг · темп {pace} кг/нед · ≈ {date}",
    "fmt.fc_gain": "📈 Цель +{delta} кг · темп {pace} кг/нед · ≈ {date}",
    "fmt.fc_no_pace": "⚖️ До цели {delta} кг — взвешивайся чаще, чтобы я посчитал темп.",
    "fmt.fc_ontrack": "✅ По плану успеваешь (к {plan})",
    "fmt.fc_offtrack": "⚠️ По темпу достигнешь ~{date}, план был {plan}",
    "fmt.fc_at_goal": "✅ Вес уже у цели ({weight} кг)",
    # --- stats: meals, macro share, heatmap
    "fmt.meal_breakdown": "🍽 По приёмам пищи (среднее за день с записями):",
    "fmt.meal_line": "• {meal}: {kcal} ккал ({pct}%)",
    "fmt.macro_share": "📊 Доли БЖУ от ккал: Б {bp}% · Ж {fp}% · У {cp}%",
    "fmt.macro_per_kg": "Белок: {v} г/кг",
    "fmt.heatmap": "📅 30 дней:",
    "fmt.heatmap_legend": "🟩 в цели ±10% · 🟨 выше цели · 🟥 перебор · ⬜ нет данных",
    # --- evening check-in personalization
    "fmt.reminders_evening_progress": "🌙 Сегодня {kcal} из {target} ккал ({status}).\nИтог: /today",
    "fmt.reminders_evening_logged": "🌙 Сегодня записано {kcal} ккал.\nИтог: /today",
    # --- auto backup
    "ok.backup_auto_on": "✅ Автобэкап включён: JSON буду присылать по воскресеньям.",
    "ok.backup_auto_off": "Автобэкап выключен.",
    "error.backup_auto_format": "Формат: /backup auto on|off",
    "inline.help_title": "Как пользоваться ботом",
    "inline.help_desc": "Напиши продукт и вес, например «банан 120 г»",
    "inline.help_body": "🍌 КБЖУ-бот: пиши продукты и вес — он посчитает калории за день. Начни с /start.",
    "inline.hint": "💡 Открой бота и отправь ему <code>{raw}</code> — запишу в дневник.",
    "error.date_format": "Неверная дата. Формат: 2026-12-18 или 18.12",
    "error.future_date": "Нельзя записать в будущее — дата позже сегодняшней.",
    "error.backdate_usage": "Формат: /add 2026-12-17 банан 100 г — запись задним числом.",
    "error.backdate_unknown": "Не нашёл: {names}. Задним числом запишу только запомненные или локальные продукты.",
    "error.invalid_choice": "Сейчас не то состояние — нажми кнопку выше или начни заново: /setup",
    "ok.backdated": "✅ Записал задним числом ({day}):\n{lines}\n{status}",
    "btn.d7": "7 дней",
    "btn.d30": "30 дней",
    "btn.day_today": "📅 Сегодня",
    # --- confirmations
    "ok.deleted": "Удалено: {name}, {grams} г.\nПосмотри обновлённый итог: /today",
    "ok.delete": "Удалил: {name}, {grams} г.\nИтог: /today",
    "ok.edit": "Исправил: {name} — теперь {new} г (было {old} г).\n{macros}{status}",
    "ok.correction": "Исправил: {name} — теперь {new} г (было {old} г).\n{macros}{status}",
    "ok.log": "Записал: {name} — {grams} г\n🍽 {meal}\n{macros}{note}{status}{badges}",
    "ok.log_remembered": "Записал (запомнил): {name} — {grams} г\n🍽 {meal}\n{macros}{note}{status}{badges}",
    "ok.log_list": "Записал:",
    "ok.daily_note": "\n⚠️ «{name}» уже записывал(а) сегодня ({count} раз(а)) — записал ещё раз.",
    "ok.day_status": "\n\n📊 День: {kcal} ккал{of} {status}{streak}",
    "ok.badges_new": "\n🏅 Новое достижение: {emoji} {title} — {desc}!",
    "ok.target_saved": "Цели сохранены. Посмотреть прогресс: /today или кнопка «📊 Итог дня».",
    "ok.reminder_on": "Готово! Напомню ежедневно в {time} ({tz}).",
    "ok.reminder_off": "Вечернее напоминание выключено.",
    "ok.water_reminder_on": "Готово! Напомню про воду в {time}.",
    "ok.water_reminder_off": "Напоминание о воде выключено.",
    "ok.timezone": "Часовой пояс установлен: {name}.",
    "ok.zone_show": "Текущий часовой пояс: {name}.\nПример: /timezone Asia/Novosibirsk",
    "ok.list_item": "• {name} — {grams} г · {kcal} ккал",
    "ok.list_item_short": "• {name} — {grams} г",
    "ok.frequent_item": "• {name} — {count} раз(а)",
    "ok.water_added": "💧 {glasses}/{target} стаканов{badges}\nНорма считается в /today и /stats. Свою норму: /waterlimit 10.",
    "ok.water_set": "💧 {glasses}/{target} стаканов за сегодня.",
    "ok.waterlimit": "✅ Норма воды: {target} стаканов в день.",
    "ok.waterlimit_show": "Твоя норма воды: {target} стаканов в день.\nЗадать свою: /waterlimit 10",
    "ok.weight_logged": "⚖️ Записал вес: {weight} кг ({day})",
    "ok.weight_before": "Было: {weight} кг ({day}) · {sign}{delta} кг",
    "ok.weight_show": "⚖️ Последний вес: {weight} кг ({day}).\nЗаписать новый: /weight 75.5",
    "ok.weight_empty": "Вес ещё не записан.\nЗаписать: /weight 75.5",
    "ok.breakfast_saved": "Сохранил твой обычный завтрак ({count} поз.):",
    "ok.breakfast_hint": "\nТеперь просто пиши «мой обычный завтрак».",
    "ok.breakfast_logged": "Записал твой обычный завтрак:",
    "ok.breakfast_empty": "Сегодня пока нет записей — нечего сохранять. Сначала запиши завтрак.",
    "ok.breakfast_none": "У тебя пока нет сохранённого обычного завтрака. Запиши завтрак, потом напиши «запомни мой завтрак».",
    "ok.breakfast_show_empty": (
        "У тебя пока нет сохранённого обычного завтрака.\n"
        "Запиши завтрак как обычно, потом отправь /breakfast save (или напиши «запомни мой завтрак»)."
    ),
    "ok.breakfast_list": "Твой обычный завтрак:",
    "ok.breakfast_eat_hint": "\nНапиши «мой обычный завтрак», чтобы записать его снова.",
    "ok.breakfast_cleared": "Обычный завтрак удалён.",
    "ok.frequent_empty": "Пока нет данных — запиши что-нибудь, и я начну считать.",
    "ok.frequent": "Твои частые продукты:",
    "ok.repeat_yesterday": "Вчера ({day}) было:",
    "ok.repeat_ask": "\nИтого: {kcal} ккал. Повторить?",
    "ok.repeat_done": "Повторил вчерашний день:",
    "ok.export_done": "Выгрузил {count} записей за всё время.",
    "ok.import_done": "✅ Импортировано записей: {imported}",
    "ok.import_skipped": "⏭ Пропущено дублей: {skipped}",
    "ok.import_errors": "⚠️ Странные строки:\n• {errors}",
    "ok.import_today": "Посмотри итог: /today",
    "ok.report_status_on": "Еженедельный отчёт: включён — каждое воскресенье в 20:00.\n/report on — включить · /report off — выключить",
    "ok.report_status_off": "Еженедельный отчёт: выключен — каждое воскресенье в 20:00.\n/report on — включить · /report off — выключить",
    "ok.report_on": "✅ Еженедельный отчёт включён: каждое воскресенье в 20:00.",
    "ok.report_off": "Еженедельный отчёт выключен.",
    "ok.report_format": "Формат: /report on или /report off.",
    "ok.lang_ru": "Язык: русский 🇷🇺",
    "ok.lang_en": "Language: English 🇬🇧",
    "ok.lang_format": "Формат: /lang ru или /lang en.",
    "ok.card_empty": "Сначала запиши что-нибудь — потом соберу карточку дня. /today",
    "ok.card_caption": "Карточка дня — сохрани в сторис или покажи друзьям 😊",
    "ok.backup_caption": "Твои данные: {count} записей еды, вес, вода, рецепты и достижения. Сохрани файл в надёжном месте.",
    "ok.reminder_status_on": "Сейчас: {time}.\nУстановить: /reminder 21:00\nВыключить: /reminder off",
    "ok.reminder_status_off": "Сейчас напоминание выключено.\nУстановить: /reminder 21:00\nВыключить: /reminder off",
    "ok.reminder_hint": "\n💡 Не хочешь забывать? Включи вечернее напоминание: /reminder 21:00",
    "ok.pick_food": "{approx}Нашёл варианты для <b>{query}</b>. Выбери продукт:",
    "ok.pick_approx": "Точных данных нет — вот ближайший вариант (оценка):\n",
    "ok.portion_ask": "Сколько грамм: <b>{name}</b>?",
    "ok.not_found": "Не нашёл: ",
    "ok.repeat_again": "🔁 {grams} г · {kcal} ккал",
    # --- recipes
    "recipe.composition_prompt": "Пришли состав «{name}» одним сообщением.\nНапример: <b>свёкла 200 г, картошка 150 г, сметана 50 г</b>\n\nОтмена: /recipe cancel",
    "recipe.bad_composition": "Не понял состав. Пример: <b>свёкла 200 г, картошка 150 г, сметана 50 г</b>",
    "recipe.unresolved": "Не нашёл: {names}.\nУточни названия и пришли состав ещё раз. Отмена: /recipe cancel",
    "recipe.header": "Состав «{name}» ({count} поз.):",
    "recipe.batch_total": "\nИтого на партию: {macros}\nСколько порций?",
    "recipe.portion_button": "{n} порц.",
    "recipe.saved": "✅ Сохранил рецепт «{name}»: {portions} порц. · {kcal} ккал/порция\n\nСъесть: <code>/recipe {name}</code>\nСписок: /recipe список",
    "recipe.list": "Твои рецепты:",
    "recipe.list_item": "• {name} — {portions} порц. · {kcal} ккал/порция",
    "recipe.list_hint": "\nСъесть: /recipe <название> [число порций]",
    "recipe.list_empty": "Рецептов пока нет. Создай: /recipe save мой борщ",
    "recipe.deleted": "Удалил рецепт «{name}».",
    "recipe.eaten": "🍲 Съел «{name}»{suffix}: {kcal} ккал/порция × {count} = {total} ккал",
    "recipe.expired": "Создание рецепта устарело. Начни заново: /recipe save <название>.",
    # --- setup wizard
    "setup.start": "Рассчитаю твою цель калорий. Ответь на несколько вопросов.\n\nТвой пол:",
    "setup.sex": "Пол:",
    "setup.male": "👨 Мужской",
    "setup.female": "👩 Женский",
    "setup.ask_age": "Сколько тебе лет? (целое число)",
    "setup.ask_height": "Рост в сантиметрах, например 175",
    "setup.ask_weight": "Текущий вес в килограммах, например 70.5",
    "setup.activity": "Насколько ты активен?",
    "setup.act.sedentary": "🪑 Сидячий (офис, мало движения)",
    "setup.act.light": "🚶 Лёгкий (прогулки 1-3 раза в неделю)",
    "setup.act.moderate": "🏃 Средний (тренировки 3-5 раз в неделю)",
    "setup.act.high": "🏋️ Высокий (тяжёлая работа/тренировки ежедневно)",
    "setup.goal": "Какая цель?",
    "setup.goal.cut": "🔥 Похудение (дефицит ~15%)",
    "setup.goal.keep": "⚖️ Поддержание",
    "setup.goal.gain": "💪 Набор массы (+10%)",
    "setup.summary": (
        "📊 Расчёт по формуле Миффлин-Сан Жеора:\n"
        "Базовый метаболизм: {bmr} ккал\n"
        "С учётом активности и цели: <b>{kcal} ккал/день</b>\n\n"
        "Б {protein} г · Ж {fat} г · У {carbs} г\n"
        "Применить как цель?"
    ),
    "setup.applied": "✅ Цель установлена: {kcal} ккал/день. Посмотри /today.",
    "setup.cancelled": "Расчёт отменён.",
    "setup.expired": "Расчёт устарел. Начни заново: /setup",
    "setup.no_sex": "Сначала выбери пол.",
    # --- meals (display)
    "meal.завтрак": "Завтрак",
    "meal.обед": "Обед",
    "meal.ужин": "Ужин",
    "meal.перекус": "Перекус",
    "meal.": "Приём пищи",
    # --- formatting
    "fmt.today": "📅 Сегодня · {tz}",
    "fmt.day": "📅 {day} · {tz}",
    "fmt.streak": "🔥 Стрик: {n} {days} подряд",
    "fmt.no_entries": "\nПока сегодня ничего не записано. Напиши, например: <b>банан 120 г</b>.",
    "fmt.no_entries_day": "\nВ этот день записей нет.",
    "fmt.total": "<b>Итого:</b> {line}",
    "fmt.remaining": "Осталось {n} ккал",
    "fmt.over": "Перебор на {n} ккал",
    "fmt.goals": "<b>Цели:</b> {items}",
    "fmt.water": "💧 Вода: {glasses}/{target} {bar}",
    "fmt.macros": "{kcal} ккал · Б {protein} г · Ж {fat} г · У {carbs} г",
    "fmt.macro_line": "{label} {value}/{target} г {bar}",
    "fmt.day_status": "\n\n📊 День: {kcal} ккал{of} {status}{streak}",
    "fmt.past_day_note": "\nЭто прошлый день — изменять можно только сегодняшние записи (/delete, /edit).",
    "fmt.stats_title": "🔥 Статистика · {days} дней",
    "fmt.stats_avg": "Среднее: <b>{avg}</b> ккал/день",
    "fmt.stats_target": " (цель {target})",
    "fmt.stats_entries": "Записей: {count}",
    "fmt.stats_no_data": "— нет записей",
    "fmt.stats_today": "Сегодня {date}",
    "fmt.stats_compare": "📈 К прошлому периоду: {sign}{pct}%",
    "fmt.stats_water": "💧 Вода в среднем: {avg}/{target} стаканов/день",
    "fmt.weight": "⚖️ Вес: {weight} кг",
    "fmt.weight_week": "⚖️ Вес: {weight} кг ({sign}{delta} за неделю)",
    "fmt.weight_spark": "⚖️ {days} дней: {first}→{last} {spark} ({min}–{max} кг)",
    "fmt.kcal_spark": "Ккал/день: {spark}",
    "fmt.badges": "🏅 Достижения: {earned}/{total} {emojis}",
    "fmt.badges_empty": "🏅 Достижения: 0/{total}",
    "fmt.card_footer_streak": "🔥 стрик {n} дн.",
    "fmt.card_caption_day": "{day}",
    "fmt.card_weight": "{w} кг",
    "fmt.card_kcal": "{kcal} ккал",
    "fmt.card_bar_protein": "Белки",
    "fmt.card_bar_fat": "Жиры",
    "fmt.card_bar_carbs": "Углеводы",
    "fmt.card_footer_kcal": "KBJU · {kcal} ккал",
    "fmt.reminders_evening": "Вечерний чек-ин 🌙 Если ещё не записал(а) еду за сегодня — отправь продукты сообщением. Итог: /today",
    "fmt.reminders_weekly": "📈 Твой недельный отчёт:\n\n{report}",
    "fmt.reminders_water": "💧 Напоминание: время выпить стакан воды! /water",
    "fmt.reminders_water_nudge": "💧 Напоминание о воде включено — не забудь выпить стакан.",
    "fmt.setup_hint": "💡 Не знаешь свою цель калорий? Рассчитай: /setup",
    "fmt.water_reminder_hint": "💡 Хочешь напоминание о воде днём: /waterreminder 13:00",
}

EN: dict[str, str] = {
    "welcome": (
        "Hi! I'll help you log food and count calories for the day.\n\n"
        "Send a product and weight: <b>buckwheat 180 g</b>. Several at once: <b>2 eggs, bread and tea with milk</b>.\n"
        "I understand portions: <b>one bar</b>, <b>a glass of juice</b>, <b>a slice of pizza</b>. Barcode — digits or a photo.\n"
        "You can name the meal: <b>lunch: buckwheat</b>.\n\n"
        "Don't know your calorie goal? Send /setup — I'll calculate it from your data.\n"
        "Buttons below: 📊 today, 💧 water, 🔥 stats, ✏️ repeat yesterday, ❓ help, ⚙️ more."
    ),
    "help": (
        "How to use:\n"
        "• Product and weight: <b>banana 120 g</b>; several at once: <b>2 eggs, bread and tea with milk</b>.\n"
        "• Meals: <b>breakfast: oatmeal</b>, <b>lunch: buckwheat</b> — otherwise guessed from time.\n"
        "• Portions: <b>one bar</b>, <b>a glass of juice</b>, <b>a slice of pizza</b>, <b>a bowl of soup</b>.\n"
        "• Fix the last entry's weight: <b>not 100, but 130 grams</b>.\n\n"
        "<b>Diary</b>\n"
        "/today — daily summary: meals, goal progress, water, streak\n"
        "/day [date] — a past day · /add date product — back-dated log\n"
        "/delete 2 — remove entry #2 · /edit 2 150 — fix its weight\n"
        "/undo — remove the last entry\n"
        "/reset — delete all food entries, with confirmation; /reset all — full diary reset\n"
        "/card — a pretty shareable day card\n"
        "/chart — 14-day calorie chart\n"
        "/myfood add <name> <kcal> <p> <f> <c> — your own foods (per 100 g)\n"
        "/kcal 350 — roughly 350 kcal without a breakdown\n"
        "/trend banana — food history in the diary\n"
        "/move 2 2026-12-17 — move entry #2 to another date\n"
        "/goalweight 72 [date] — goal weight and ETA forecast\n"
        "/stats — week or month: average, chart, streak, weight, badges 🏅\n"
        "/weight 75.5 — log body weight\n"
        "/water — +1 glass; /water 5 — set; /waterlimit 10 — custom goal\n"
        "/repeat — repeat yesterday\n"
        "/recipe save <name> — create a recipe; /recipe <name> — eat a portion\n"
        "/export — CSV for Excel · /import — upload CSV back\n"
        "/backup — all data as JSON · /backup auto on — send it every Sunday\n\n"
        "<b>Settings</b>\n"
        "/setup — calculate your calorie goal from height, weight and activity\n"
        "/target 2000 120 70 220 — manual goal: kcal, protein, fat, carbs\n"
        "/reminder 21:00 — evening reminder; /waterreminder 13:00 — water reminder\n"
        "/report on|off — weekly report · /lang ru — язык (Русский)\n"
        "/timezone Asia/Novosibirsk — timezone\n"
        "/breakfast — usual breakfast (save / clear) · /frequent — frequent foods\n\n"
        "The bot also works inline: type <b>@your_bot banana 100</b> in any chat.\n"
        "Values are approximate and don't replace the product label or medical advice."
    ),
    "recipe_help": (
        "Recipes — big dishes made of several ingredients:\n"
        "• <b>/recipe save my borscht</b> — then send the composition: «beets 200 g, potato 150 g»\n"
        "• <b>/recipe list</b> — what's saved\n"
        "• <b>/recipe my borscht</b> — eat one portion; <b>/recipe my borscht 2</b> — two\n"
        "• <b>/recipe delete my borscht</b> — remove · <b>/recipe cancel</b> — cancel creation"
    ),
    "btn.today": "📊 Today",
    "btn.water": "💧 Water",
    "btn.stats": "🔥 Stats",
    "btn.repeat": "✏️ Repeat yesterday",
    "btn.help": "❓ Help",
    "btn.plus1": "💧 +1",
    "btn.minus1": "💧 −1",
    "btn.cancel": "Cancel",
    "btn.no": "❌ No",
    "btn.apply": "✅ Apply",
    "error.generic": "Something went wrong. Please try again later.",
    "error.no_entries_today": "Nothing to undo today yet.",
    "error.no_records": "No data yet — log something and I'll start counting.",
    "error.no_export": "Nothing to export yet — log something first.",
    "error.not_found_number": "No entry #{index}. See the list: /today",
    "error.grams_positive": "Weight must be a positive number, e.g. /edit 2 150.",
    "error.weight_range": "Weight must be between 20 and 300 kg, e.g. /weight 75.5",
    "error.food_not_found": (
        "Couldn't find a product with full nutrition data. Try a more precise name or send a barcode.\n"
        "Example: «cottage cheese 5% 150 g»."
    ),
    "error.food_not_found_short": "Not found: «{query}». Try a more precise name or send a barcode.",
    "error.empty_text": "Send a product name, e.g.: buckwheat 180 g. Several at once: «2 eggs, bread and tea with milk».",
    "error.barcode_not_found": "Barcode not found or the product has no full nutrition data. Try searching by name.",
    "error.barcode_unreadable": "Couldn't read the barcode. Send a clear photo right above it or type the digits as text.",
    "error.barcode_read_no_product": "Barcode {code} read, but the product isn't in the catalog or lacks full nutrition data.",
    "error.pick_expired": "This card expired. Send the product again.",
    "error.pick_failed": "Couldn't pick the product. Try searching again.",
    "error.zone_not_found": "Unknown IANA zone. Example: Asia/Novosibirsk or Europe/Moscow.",
    "error.target_format": "Format: /target calories protein fat carbs\nExample: /target 2000 120 70 220",
    "error.target_numbers": "Enter four positive numbers: kcal, protein, fat, carbs.",
    "error.reminder_format": "Use HH:MM format, e.g. /reminder 21:00, or /reminder off.",
    "error.water_format": "Format: /water (+1 glass), /water 5 (set), /water reset.",
    "error.water_range": "Enter a number of glasses from 0 to 50.",
    "error.waterlimit_format": "Daily goal must be between 1 and 30 glasses.",
    "error.delete_format": "Format: /delete 2 — remove entry #2 from /today.",
    "error.edit_format": "Format: /edit 2 150 — change entry #2 to 150 g.\nNumbers come from /today.",
    "error.download_failed": "Couldn't download the file. Try sending it again.",
    "error.recipe_unknown": "Recipe «{name}» not found. See: /recipe list",
    "error.recipe_name_needed": "Give it a name: /recipe save my borscht",
    "error.recipe_portions": "Portions must be between 1 and 20.",
    "error.repeat_nothing": "Nothing to repeat from yesterday.",
    "error.repeat_expired": "This offer expired. Send /repeat again.",
    "error.cancelled": "Search cancelled.",
    "error.repeat_cancelled": "Repeat cancelled.",
    "error.recipe_cancelled": "Recipe creation cancelled.",
    "error.nothing_to_cancel": "Nothing is being created right now.",
    "error.forgot_food": "«{name}» is not in the diary",
    "error.nothing_correct": "Nothing logged today yet — nothing to fix.",
    "error.setup_bad_age": "Age must be a whole number from 10 to 100.",
    "error.setup_bad_height": "Height must be a number from 100 to 250 cm.",
    "error.setup_bad_weight": "Weight must be a number from 20 to 300 kg.",
    "error.rate_limit": "Too many catalog requests — wait a minute and try again.",
    "error.waterreminder_format": "Format: /waterreminder 13:00 [16:00] or /waterreminder off.",
    "ok.reset_ask": "🗑 What should I delete?\n"
    "• «All entries» — every food log, all time\n"
    "• «Full reset» — food, water, weight, recipes, badges and product memory\n\n"
    "Profile, goals, language and settings stay.",
    "ok.reset_done": "🗑 Removed {n} food entries.\nProfile, goals and settings kept.",
    "ok.reset_done_all": "🗑 Full reset: food {food}, water {water}, weight {weight}, recipes {recipes}, memory {aliases}.\n"
    "Profile, goals and settings kept.",
    "ok.reset_cancelled": "Cancelled — nothing was removed.",
    "btn.reset": "🗑 All entries",
    "btn.reset_all": "⚠️ Full reset",
    "btn.undo": "↩️ Undo last",
    "ok.undone": "↩️ Removed: {name}, {grams} g.\nSummary: /today",
    "ok.undone_batch": "↩️ Removed what was logged: {n} items.\nSummary: /today",
    "ok.undo_expired": "Already undone.",
    "ok.more_title": "⚙️ Quick commands — tap one:",
    "ok.more_closed": "Menu closed. Reopen with the «More» button or /help.",
    "btn.more": "⚙️ More",
    "btn.close": "❌ Close",
    "btn.undo_batch": "↩️ Undo all",
    "btn.menu_setup": "🧮 Goal · /setup",
    "btn.menu_chart": "📈 Chart · /chart",
    "btn.menu_reset": "🗑 Reset · /reset",
    "btn.menu_lang": "🌐 Language · /lang",
    "btn.menu_backup": "💾 Backup · /backup",
    "btn.menu_export": "📤 Export · /export",
    "btn.menu_card": "🖼 Card · /card",
    "fmt.chart_title": "📈 Calories · {days} days",
    "fmt.chart_target": "Target {n}",
    # --- custom foods
    "ok.myfood_added": "✅ My food: {name} — {kcal} kcal/100 g (P {protein} · F {fat} · C {carbs})",
    "error.myfood_exists": "Already in your list: {name}",
    "ok.myfood_list": "🧾 My foods:",
    "ok.myfood_list_item": "• {name} — {kcal} kcal/100 g (P {protein} · F {fat} · C {carbs})",
    "ok.myfood_empty": "No custom foods yet. Add one:\n/myfood add stew 95 5 7 12 (values per 100 g)",
    "ok.myfood_deleted": "🗑 Removed my food: {name}",
    "error.myfood_format": "Format: /myfood add <name> <kcal> <p> <f> <c> — values per 100 g\n/myfood list · /myfood del <name>",
    "error.myfood_not_found": "Not among your foods: {name}",
    # --- quick calories / trend / move / goal weight
    "ok.kcal_logged": "⚡ Logged roughly {kcal} kcal: {name}\n{status}",
    "ok.kcal_default_name": "Calories (estimate)",
    "error.kcal_format": "Format: /kcal 350 [name]",
    "fmt.trend_title": "📈 {name}: {count} entries",
    "fmt.trend_avg": "Average portion: {grams} g · {kcal} kcal",
    "fmt.trend_recent": "Recent:",
    "fmt.trend_item": "• {date} — {grams} g · {kcal} kcal",
    "error.trend_empty": "No entries for «{name}».",
    "error.trend_usage": "Format: /trend banana",
    "ok.moved": "📅 Moved: {name} → {date}",
    "error.move_format": "Format: /move 2 2026-12-17 — move entry #2 to that date.",
    "ok.goalweight_set": "⚖️ Goal weight: {weight} kg{deadline}",
    "ok.goalweight_cleared": "Goal weight cleared.",
    "error.goalweight_format": "Format: /goalweight 72 [2026-06-01] · /goalweight off",
    "fmt.fc_loss": "📉 {delta} kg to go · pace {pace} kg/wk · ≈ {date}",
    "fmt.fc_gain": "📈 +{delta} kg to go · pace {pace} kg/wk · ≈ {date}",
    "fmt.fc_no_pace": "⚖️ {delta} kg to go — weigh in more often so I can compute the pace.",
    "fmt.fc_ontrack": "✅ On track (by {plan})",
    "fmt.fc_offtrack": "⚠️ At this pace ~{date}, plan was {plan}",
    "fmt.fc_at_goal": "✅ Weight is at the goal ({weight} kg)",
    # --- stats: meals, macro share, heatmap
    "fmt.meal_breakdown": "🍽 By meal (average per logged day):",
    "fmt.meal_line": "• {meal}: {kcal} kcal ({pct}%)",
    "fmt.macro_share": "📊 Macro calorie split: P {bp}% · F {fp}% · C {cp}%",
    "fmt.macro_per_kg": "Protein: {v} g/kg",
    "fmt.heatmap": "📅 30 days:",
    "fmt.heatmap_legend": "🟩 within ±10% of goal · 🟨 above · 🟥 over · ⬜ no data",
    # --- evening check-in personalization
    "fmt.reminders_evening_progress": "🌙 Today {kcal} of {target} kcal ({status}).\nSummary: /today",
    "fmt.reminders_evening_logged": "🌙 {kcal} kcal logged today.\nSummary: /today",
    # --- auto backup
    "ok.backup_auto_on": "✅ Auto-backup on: I'll send the JSON every Sunday.",
    "ok.backup_auto_off": "Auto-backup off.",
    "error.backup_auto_format": "Format: /backup auto on|off",
    "inline.help_title": "How to use the bot",
    "inline.help_desc": "Send a product and weight, e.g. «banana 100 g»",
    "inline.help_body": "🍌 KBJU bot: send foods and weight — it counts the day's calories. Start with /start.",
    "inline.hint": "💡 Open the bot and send it <code>{raw}</code> — it will be logged.",
    "error.date_format": "Bad date. Format: 2026-12-18 or 18.12",
    "error.future_date": "Cannot log into the future — the date is later than today.",
    "error.backdate_usage": "Format: /add 2026-12-17 banana 100 g — back-dated entry.",
    "error.backdate_unknown": "Not found: {names}. Back-dating works only for remembered or local products.",
    "error.invalid_choice": "Wrong step — tap a button above or start over: /setup",
    "ok.backdated": "✅ Back-dated ({day}):\n{lines}\n{status}",
    "btn.d7": "7 days",
    "btn.d30": "30 days",
    "btn.day_today": "📅 Today",
    "ok.deleted": "Removed: {name}, {grams} g.\nSee the updated summary: /today",
    "ok.delete": "Removed: {name}, {grams} g.\nSummary: /today",
    "ok.edit": "Fixed: {name} — now {new} g (was {old} g).\n{macros}{status}",
    "ok.correction": "Fixed: {name} — now {new} g (was {old} g).\n{macros}{status}",
    "ok.log": "Logged: {name} — {grams} g\n🍽 {meal}\n{macros}{note}{status}{badges}",
    "ok.log_remembered": "Logged (remembered): {name} — {grams} g\n🍽 {meal}\n{macros}{note}{status}{badges}",
    "ok.log_list": "Logged:",
    "ok.daily_note": "\n⚠️ «{name}» was already logged today ({count} times) — logged again.",
    "ok.day_status": "\n\n📊 Day: {kcal} kcal{of} {status}{streak}",
    "ok.badges_new": "\n🏅 New badge: {emoji} {title} — {desc}!",
    "ok.target_saved": "Goal saved. See progress: /today or the «📊 Today» button.",
    "ok.reminder_on": "Done! I'll remind you daily at {time} ({tz}).",
    "ok.reminder_off": "Evening reminder is off.",
    "ok.water_reminder_on": "Done! Water reminder at {time}.",
    "ok.water_reminder_off": "Water reminder is off.",
    "ok.timezone": "Timezone set: {name}.",
    "ok.zone_show": "Current timezone: {name}.\nExample: /timezone Asia/Novosibirsk",
    "ok.list_item": "• {name} — {grams} g · {kcal} kcal",
    "ok.list_item_short": "• {name} — {grams} g",
    "ok.frequent_item": "• {name} — {count}×",
    "ok.water_added": "💧 {glasses}/{target} glasses{badges}\nTracked in /today and /stats. Custom goal: /waterlimit 10.",
    "ok.water_set": "💧 {glasses}/{target} glasses today.",
    "ok.waterlimit": "✅ Water goal: {target} glasses a day.",
    "ok.waterlimit_show": "Your water goal: {target} glasses a day.\nSet your own: /waterlimit 10",
    "ok.weight_logged": "⚖️ Weight logged: {weight} kg ({day})",
    "ok.weight_before": "Was: {weight} kg ({day}) · {sign}{delta} kg",
    "ok.weight_show": "⚖️ Last weight: {weight} kg ({day}).\nLog a new one: /weight 75.5",
    "ok.weight_empty": "No weight logged yet.\nLog one: /weight 75.5",
    "ok.breakfast_saved": "Saved your usual breakfast ({count} items):",
    "ok.breakfast_hint": "\nNow just send «my usual breakfast».",
    "ok.breakfast_logged": "Logged your usual breakfast:",
    "ok.breakfast_empty": "Nothing logged today yet — nothing to save. Log breakfast first.",
    "ok.breakfast_none": "No saved breakfast yet. Log breakfast, then send «save my breakfast».",
    "ok.breakfast_show_empty": (
        "No saved breakfast yet.\nLog breakfast as usual, then send /breakfast save (or «save my breakfast»)."
    ),
    "ok.breakfast_list": "Your usual breakfast:",
    "ok.breakfast_eat_hint": "\nSend «my usual breakfast» to log it again.",
    "ok.breakfast_cleared": "Usual breakfast cleared.",
    "ok.frequent_empty": "No data yet — log something and I'll start counting.",
    "ok.frequent": "Your frequent foods:",
    "ok.repeat_yesterday": "Yesterday ({day}):",
    "ok.repeat_ask": "\nTotal: {kcal} kcal. Repeat?",
    "ok.repeat_done": "Repeated yesterday:",
    "ok.export_done": "Exported {count} entries, all time.",
    "ok.import_done": "✅ Imported entries: {imported}",
    "ok.import_skipped": "⏭ Skipped duplicates: {skipped}",
    "ok.import_errors": "⚠️ Strange rows:\n• {errors}",
    "ok.import_today": "See the summary: /today",
    "ok.report_status_on": "Weekly report: on — every Sunday at 20:00.\n/report on — enable · /report off — disable",
    "ok.report_status_off": "Weekly report: off — every Sunday at 20:00.\n/report on — enable · /report off — disable",
    "ok.report_on": "✅ Weekly report enabled: every Sunday at 20:00.",
    "ok.report_off": "Weekly report disabled.",
    "ok.report_format": "Format: /report on or /report off.",
    "ok.lang_ru": "Язык: русский 🇷🇺",
    "ok.lang_en": "Language: English 🇬🇧",
    "ok.lang_format": "Format: /lang ru or /lang en.",
    "ok.card_empty": "Log something first — then I'll build the day card. /today",
    "ok.card_caption": "Day card — save it to stories or show your friends 😊",
    "ok.backup_caption": "Your data: {count} food logs, weight, water, recipes and badges. Keep this file safe.",
    "ok.reminder_status_on": "Now: {time}.\nSet: /reminder 21:00\nTurn off: /reminder off",
    "ok.reminder_status_off": "Reminder is off.\nSet: /reminder 21:00\nTurn off: /reminder off",
    "ok.reminder_hint": "\n💡 Don't want to forget? Enable the evening reminder: /reminder 21:00",
    "ok.pick_food": "{approx}Found options for <b>{query}</b>. Pick a product:",
    "ok.pick_approx": "No exact data — closest match (estimate):\n",
    "ok.portion_ask": "How many grams: <b>{name}</b>?",
    "ok.not_found": "Not found: ",
    "ok.repeat_again": "🔁 {grams} g · {kcal} kcal",
    "recipe.composition_prompt": (
        "Send the composition of «{name}» in one message.\n"
        "Example: <b>beets 200 g, potato 150 g, sour cream 50 g</b>\n\nCancel: /recipe cancel"
    ),
    "recipe.bad_composition": "Didn't understand the composition. Example: <b>beets 200 g, potato 150 g, sour cream 50 g</b>",
    "recipe.unresolved": "Not found: {names}.\nClarify the names and send again. Cancel: /recipe cancel",
    "recipe.header": "Composition of «{name}» ({count} items):",
    "recipe.batch_total": "\nBatch total: {macros}\nHow many portions?",
    "recipe.portion_button": "{n} portion(s)",
    "recipe.saved": "✅ Saved recipe «{name}»: {portions} portions · {kcal} kcal/portions\n\nEat: <code>/recipe {name}</code>\nList: /recipe list",
    "recipe.list": "Your recipes:",
    "recipe.list_item": "• {name} — {portions} portions · {kcal} kcal per portion",
    "recipe.list_hint": "\nEat: /recipe <name> [portions]",
    "recipe.list_empty": "No recipes yet. Create one: /recipe save my borscht",
    "recipe.deleted": "Deleted recipe «{name}».",
    "recipe.eaten": "🍲 Ate «{name}»{suffix}: {kcal} kcal per portion × {count} = {total} kcal",
    "recipe.expired": "Recipe creation expired. Start again: /recipe save <name>.",
    "setup.start": "I'll calculate your calorie goal. A few questions.\n\nYour sex:",
    "setup.sex": "Sex:",
    "setup.male": "👨 Male",
    "setup.female": "👩 Female",
    "setup.ask_age": "How old are you? (whole number)",
    "setup.ask_height": "Height in centimeters, e.g. 175",
    "setup.ask_weight": "Current weight in kilograms, e.g. 70.5",
    "setup.activity": "How active are you?",
    "setup.act.sedentary": "🪑 Sedentary (office, little movement)",
    "setup.act.light": "🚶 Light (walks 1-3 times a week)",
    "setup.act.moderate": "🏃 Moderate (workouts 3-5 times a week)",
    "setup.act.high": "🏋️ High (heavy job / daily workouts)",
    "setup.goal": "What's the goal?",
    "setup.goal.cut": "🔥 Lose weight (~15% deficit)",
    "setup.goal.keep": "⚖️ Maintain",
    "setup.goal.gain": "💪 Gain muscle (+10%)",
    "setup.summary": (
        "📊 Mifflin-St Jeor estimate:\n"
        "Basal metabolism: {bmr} kcal\n"
        "With activity and goal: <b>{kcal} kcal/day</b>\n\n"
        "P {protein} g · F {fat} g · C {carbs} g\n"
        "Apply as your goal?"
    ),
    "setup.applied": "✅ Goal set: {kcal} kcal/day. Check /today.",
    "setup.cancelled": "Calculation cancelled.",
    "setup.expired": "Calculation expired. Start again: /setup",
    "setup.no_sex": "Pick your sex first.",
    "meal.завтрак": "Breakfast",
    "meal.обед": "Lunch",
    "meal.ужин": "Dinner",
    "meal.перекус": "Snack",
    "meal.": "Meal",
    "fmt.today": "📅 Today · {tz}",
    "fmt.day": "📅 {day} · {tz}",
    "fmt.streak": "🔥 Streak: {n} {days}",
    "fmt.no_entries": "\nNothing logged today yet. Try, for example: <b>banana 120 g</b>.",
    "fmt.no_entries_day": "\nNo entries on this day.",
    "fmt.total": "<b>Total:</b> {line}",
    "fmt.remaining": "{n} kcal left",
    "fmt.over": "{n} kcal over",
    "fmt.goals": "<b>Goals:</b> {items}",
    "fmt.water": "💧 Water: {glasses}/{target} {bar}",
    "fmt.macros": "{kcal} kcal · P {protein} g · F {fat} g · C {carbs} g",
    "fmt.macro_line": "{label} {value}/{target} g {bar}",
    "fmt.day_status": "\n\n📊 Day: {kcal} kcal{of} {status}{streak}",
    "fmt.past_day_note": "\nThis is a past day — only today's entries can be changed (/delete, /edit).",
    "fmt.stats_title": "🔥 Stats · last {days} days",
    "fmt.stats_avg": "Average: <b>{avg}</b> kcal/day",
    "fmt.stats_target": " (goal {target})",
    "fmt.stats_entries": "Entries: {count}",
    "fmt.stats_no_data": "— no entries",
    "fmt.stats_today": "Today {date}",
    "fmt.stats_compare": "📈 vs previous period: {sign}{pct}%",
    "fmt.stats_water": "💧 Water on average: {avg}/{target} glasses/day",
    "fmt.weight": "⚖️ Weight: {weight} kg",
    "fmt.weight_week": "⚖️ Weight: {weight} kg ({sign}{delta} this week)",
    "fmt.weight_spark": "⚖️ {days} days: {first}→{last} {spark} ({min}–{max} kg)",
    "fmt.kcal_spark": "kcal/day: {spark}",
    "fmt.badges": "🏅 Badges: {earned}/{total} {emojis}",
    "fmt.badges_empty": "🏅 Badges: 0/{total}",
    "fmt.card_footer_streak": "🔥 {n}-day streak",
    "fmt.card_caption_day": "{day}",
    "fmt.card_weight": "{w} kg",
    "fmt.card_kcal": "{kcal} kcal",
    "fmt.card_bar_protein": "Protein",
    "fmt.card_bar_fat": "Fat",
    "fmt.card_bar_carbs": "Carbs",
    "fmt.card_footer_kcal": "KBJU · {kcal} kcal",
    "fmt.reminders_evening": "Evening check-in 🌙 Haven't logged food today? Send it now. Summary: /today",
    "fmt.reminders_weekly": "📈 Your weekly report:\n\n{report}",
    "fmt.reminders_water": "💧 Reminder: time for a glass of water! /water",
    "fmt.reminders_water_nudge": "💧 Water reminder is on — don't forget a glass.",
    "fmt.setup_hint": "💡 No calorie goal yet? Calculate it: /setup",
    "fmt.water_reminder_hint": "💡 Want a daytime water reminder: /waterreminder 13:00",
}

STRINGS: dict[str, dict[str, str]] = {"ru": RU, "en": EN}


def t(key: str, lang: str = "ru", **kwargs) -> str:
    table = STRINGS.get(lang) or STRINGS["ru"]
    template = table.get(key)
    if template is None:
        template = STRINGS["ru"].get(key, key)
    if kwargs:
        try:
            return template.format_map(_SafeDict(kwargs))
        except (IndexError, KeyError, ValueError):
            return template
    return template


def lang_of(user: dict | None) -> str:
    if user and user.get("lang") in STRINGS:
        return user["lang"]
    return "ru"


# Keys referenced from achievements / card (kept here so the tables stay complete).
ACHIEVEMENT_TITLES: dict[str, tuple[str, str]] = {
    "first_log": ("Первый шаг", "First step"),
    "entries50": ("Полсотни", "Half a hundred"),
    "streak7": ("Неделя в огне", "Week on fire"),
    "streak30": ("Месяц дисциплины", "Month of discipline"),
    "water5": ("Гидратация", "Hydration"),
    "perfect_day": ("Идеальный день", "Perfect day"),
    "weigher": ("На весу", "On the scale"),
}

ACHIEVEMENT_DESCS: dict[str, tuple[str, str]] = {
    "first_log": ("Записать первый продукт", "Log your first product"),
    "entries50": ("50 записей в дневнике", "50 entries in the diary"),
    "streak7": ("Стрик 7 дней подряд", "7-day streak"),
    "streak30": ("Стрик 30 дней подряд", "30-day streak"),
    "water5": ("5 дней с нормой воды", "5 days of hitting the water goal"),
    "perfect_day": ("День в пределах 5% от цели калорий", "A day within 5% of the calorie goal"),
    "weigher": ("10 взвешиваний", "10 weigh-ins"),
}
