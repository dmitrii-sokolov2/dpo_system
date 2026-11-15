from app.database import SessionLocal, engine
from app import models, schemas, crud

# Создаем таблицы, если их нет
models.Base.metadata.create_all(bind=engine)

db = SessionLocal()

# Список курсов с точными ссылками и данными с портала АГУ
courses_to_import = [
    {
        "name": "Инновационный стратегический менеджмент: проектирование операционного развития",
        "code": "ISM-464",
        "hours": 464,
        "form": "Дистанционная",
        "external_url": "https://dop.asu-edu.ru/local/crw/course.php?id=1014"
    },
    {
        "name": "Юриспруденция",
        "code": "LAW-500",
        "hours": 500,
        "form": "Аудиторные занятия, Видеоуроки",
        "external_url": "https://dop.asu-edu.ru/local/crw/course.php?id=187"
    }
]

print("⏳ Начинаем импорт курсов с портала АГУ...")

count = 0
for item in courses_to_import:
    # Проверяем, нет ли уже такого курса (по названию)
    existing = db.query(models.Program).filter(models.Program.name == item["name"]).first()
    
    if not existing:
        new_program = models.Program(
            name=item["name"],
            code=item["code"],
            hours=item["hours"],
            form=item["form"],
            external_url=item["external_url"]
        )
        db.add(new_program)
        count += 1
        print(f"✅ Добавлен: {item['name']}")
    else:
        print(f"⚠️ Курс '{item['name']}' уже существует, пропускаем.")

db.commit()
db.close()

print(f"\n🎉 Успешно импортировано {count} новых курсов!")
print("Теперь они должны появиться на главной странице.")