from fastapi import FastAPI, Depends, Request, HTTPException, Form
from fastapi.responses import HTMLResponse, RedirectResponse
from fastapi.templating import Jinja2Templates
from sqlalchemy.orm import Session
from datetime import date, timedelta
import uuid
import csv
import io
from fastapi.staticfiles import StaticFiles
from fastapi.responses import StreamingResponse

from . import auth
from . import models, schemas, crud
from .database import engine, get_db, SessionLocal
from .email_sender import send_magic_link

models.Base.metadata.create_all(bind=engine)

db = SessionLocal()
if not db.query(models.User).filter(models.User.username == "admin").first():
    admin_user = models.User(
        username="admin",
        hashed_password=auth.get_password_hash("admin"),
        role="admin"
    )
    db.add(admin_user)
    db.commit()
db.close()

app = FastAPI(title="Система документооборота ДПО")
app.mount("/static", StaticFiles(directory="app/static"), name="static")
templates = Jinja2Templates(directory="templates")


@app.get("/login", response_class=HTMLResponse)
def login_page(request: Request, error: str = None):
    return templates.TemplateResponse(
        request=request, name="login.html", context={"active_page": "login", "error": error}
    )

@app.post("/login")
def login_submit(
    request: Request,
    username: str = Form(...), 
    password: str = Form(...), 
    db: Session = Depends(get_db)
):
    user = db.query(models.User).filter(models.User.username == username).first()
    if not user or not auth.verify_password(password, user.hashed_password):
        return RedirectResponse(url="/login?error=Неверный логин или пароль", status_code=303)
    
    access_token_expires = timedelta(minutes=auth.ACCESS_TOKEN_EXPIRE_MINUTES)
    access_token = auth.create_access_token(
        data={"sub": user.username}, expires_delta=access_token_expires
    )
    
    response = RedirectResponse(url="/admin", status_code=303)
    response.set_cookie(
        key="access_token", 
        value=access_token, 
        httponly=True, 
        max_age=1800
    )
    response.set_cookie(
        key="username", 
        value=user.username, 
        max_age=1800
    )
    return response

@app.get("/logout")
def logout():
    response = RedirectResponse(url="/", status_code=303)
    response.delete_cookie("access_token")
    return response

@app.get("/", response_class=HTMLResponse)
def index(request: Request, db: Session = Depends(get_db)):
    programs = crud.get_programs(db)
    listeners = crud.get_listeners(db)
    applications = crud.get_applications(db)
    return templates.TemplateResponse(
        request=request, name="index.html",
        context={"programs": programs, "listeners": listeners, "applications": applications, "active_page": "home"}
    )

@app.get("/apply", response_class=HTMLResponse)
def apply_form(request: Request, program_id: int = None, db: Session = Depends(get_db)):
    programs = crud.get_programs(db)
    return templates.TemplateResponse(
        request=request, name="apply.html",
        context={"programs": programs, "active_page": "apply", "selected_program_id": program_id}
    )

@app.post("/apply")
def apply_submit(
    last_name: str = Form(...),
    first_name: str = Form(...),
    middle_name: str = Form(None),
    email: str = Form(...),
    phone: str = Form(None),
    snils: str = Form(None),
    organization: str = Form(None),
    program_id: int = Form(...),
    comment: str = Form(None),
    db: Session = Depends(get_db)
):
    existing_listener = db.query(models.Listener).filter(models.Listener.email == email).first()
    
    if existing_listener:
        listener = existing_listener
    else:
        new_listener_data = schemas.ListenerCreate(
            last_name=last_name, first_name=first_name, middle_name=middle_name,
            email=email, phone=phone, snils=snils, organization=organization
        )
        listener = crud.create_listener(db, new_listener_data)

    new_app_data = schemas.ApplicationCreate(
        listener_id=listener.id, program_id=program_id, comment=comment
    )
    application = crud.create_application(db, new_app_data)

    return RedirectResponse(url="/admin", status_code=303)

@app.get("/apply/success/{app_id}", response_class=HTMLResponse)
def apply_success(request: Request, app_id: int, db: Session = Depends(get_db)):
    application = db.query(models.Application).filter(models.Application.id == app_id).first()
    if not application:
        raise HTTPException(status_code=404, detail="Заявление не найдено")
    
    return templates.TemplateResponse(
        request=request, name="success.html", context={"application": application}
    )


@app.get("/admin", response_class=HTMLResponse)
def admin_panel(
    request: Request, 
    tab: str = "new",
    db: Session = Depends(get_db), 
    current_user: models.User = Depends(auth.get_current_user)
):
    if not current_user or current_user.role not in ["employee", "admin"]:
        return RedirectResponse(url="/login", status_code=303)

    all_applications = crud.get_applications(db)
    programs = crud.get_programs(db)

    total_apps = len(all_applications)
    new_apps = sum(1 for a in all_applications if a.status == 'new')
    accepted_apps = sum(1 for a in all_applications if a.status == 'accepted')
    rejected_apps = sum(1 for a in all_applications if a.status == 'rejected')
    recalled_apps = sum(1 for a in all_applications if a.status == 'recalled')
    pending_apps = sum(1 for a in all_applications if a.status == 'pending_payment')

    template_name = "admin.html"
    page_title_main = "Новые"
    page_title_accent = "заявления"

    if tab == "new":
        applications = [a for a in all_applications if a.status == 'new']
        active_page = "admin_new"
        page_title_main, page_title_accent = "Новые", "заявления"

    elif tab == "in_progress":
        applications = [a for a in all_applications if a.status == 'pending_payment']
        active_page = "admin_progress"
        page_title_main, page_title_accent = "Заявления", "в работе" # <--- Добавили заголовок

    elif tab == "all":
        applications = all_applications
        active_page = "admin_all"
        page_title_main, page_title_accent = "Все", "заявки"

    elif tab == "accepted":
        applications = [a for a in all_applications if a.status == 'accepted']
        active_page = "admin_accepted"
        page_title_main, page_title_accent = "Зачисленные", "слушатели"

    elif tab == "rejected":
        applications = [a for a in all_applications if a.status == 'rejected']
        active_page = "admin_rejected"
        page_title_main, page_title_accent = "Отклонённые", "заявки"

    elif tab == "recalled":
        applications = [a for a in all_applications if a.status == 'recalled']
        active_page = "admin_recalled"
        page_title_main, page_title_accent = "Отозванные", "заявки"

    else:
        applications = [a for a in all_applications if a.status == 'new']
        active_page = "admin_new"
        page_title_main, page_title_accent = "Новые", "заявления"

    for app in applications:
        app.listener_name = f"{app.listener.last_name} {app.listener.first_name}"
        app.program_name = app.program.name

    return templates.TemplateResponse(
        request=request,
        name=template_name,
        context={
            "applications": applications,
            "programs": programs,
            "active_page": active_page,
            "current_user": current_user,
            "page_title_main": page_title_main,
            "page_title_accent": page_title_accent,
            "stats": {
                "total": total_apps,
                "new": new_apps,
                "accepted": accepted_apps,
                "rejected": rejected_apps,
                "recalled": recalled_apps,
                "pending": pending_apps
            }
        }
    )

@app.get("/admin/detail/{app_id}", response_class=HTMLResponse)
def admin_detail_page(
    request: Request, 
    app_id: int, 
    db: Session = Depends(get_db), 
    current_user: models.User = Depends(auth.get_current_user)
):
    if not current_user or current_user.role not in ["employee", "admin"]:
        return RedirectResponse(url="/login", status_code=303)

    app = db.query(models.Application).filter(models.Application.id == app_id).first()
    if not app:
        raise HTTPException(status_code=404, detail="Заявление не найдено")

    app.listener_name = f"{app.listener.last_name} {app.listener.first_name}"
    app.program_name = app.program.name

    return templates.TemplateResponse(
        request=request, 
        name="admin_detail.html", 
        context={"app": app, "active_page": "admin"}
    )

@app.post("/admin/update-status/{app_id}")
def admin_update_status(app_id: int, new_status: str = Form(...), db: Session = Depends(get_db)):
    crud.update_application_status(db, app_id, new_status)
    return RedirectResponse(url="/admin", status_code=303)


@app.post("/check-status", response_class=HTMLResponse)
def check_status(request: Request, email: str = Form(...), db: Session = Depends(get_db)):
    listener = db.query(models.Listener).filter(models.Listener.email == email).first()
    
    if listener:
        token = str(uuid.uuid4())
        applications = db.query(models.Application).filter(models.Application.listener_id == listener.id).all()
        for app in applications:
            app.magic_token = token
        db.commit()
        send_magic_link(email, token)

        return templates.TemplateResponse(
            request=request, name="email_sent.html", 
            context={"email": email, "active_page": "home"}
        )
    
    return templates.TemplateResponse(
        request=request, name="email_sent.html", 
        context={"email": email, "active_page": "home"}
    )

@app.get("/status/view/{token}", response_class=HTMLResponse)
def view_status_by_token(request: Request, token: str, db: Session = Depends(get_db)):
    applications = db.query(models.Application).filter(models.Application.magic_token == token).all()
    for app in applications:
        app.program_name = app.program.name
    return templates.TemplateResponse(
        request=request, name="status_result.html",
        context={"applications": applications, "active_page": "home"}
    )

@app.get("/admin/users", response_class=HTMLResponse)
def admin_users(request: Request, db: Session = Depends(get_db), current_user: models.User = Depends(auth.get_current_user)):
    if not current_user or current_user.role != "admin":
        raise HTTPException(status_code=403, detail="Доступ запрещен. Только для главного администратора.")
    
    users = db.query(models.User).all()
    return templates.TemplateResponse(
        request=request, name="admin_users.html",
        context={"users": users, "active_page": "admin_users", "current_user": current_user}
    )

@app.post("/admin/users/create")
def admin_create_user(
    username: str = Form(...),
    password: str = Form(...),
    db: Session = Depends(get_db),
    current_user: models.User = Depends(auth.get_current_user)
):
    if not current_user or current_user.role != "admin":
        raise HTTPException(status_code=403, detail="Доступ запрещен.")
    
    existing = db.query(models.User).filter(models.User.username == username).first()
    if existing:
        return RedirectResponse(url="/admin/users?error=Такой логин уже существует", status_code=303)

    new_user = models.User(
        username=username,
        hashed_password=auth.get_password_hash(password),
        role="employee"
    )
    db.add(new_user)
    db.commit()
    return RedirectResponse(url="/admin/users", status_code=303)

@app.get("/admin/programs", response_class=HTMLResponse)
def admin_programs(request: Request, db: Session = Depends(get_db)):
    if not request.cookies.get("access_token"):
         return RedirectResponse(url="/login", status_code=303)

    programs = crud.get_programs(db)
    return templates.TemplateResponse(
        request=request, name="admin_programs.html",
        context={"programs": programs, "active_page": "admin_programs"}
    )

@app.post("/admin/programs/create")
def admin_create_program(
    name: str = Form(...),
    code: str = Form(None),
    hours: int = Form(None),
    form: str = Form(None),
    external_url: str = Form(None), 
    db: Session = Depends(get_db)
):
    program_data = schemas.ProgramCreate(
        name=name, 
        code=code, 
        hours=hours, 
        form=form, 
        external_url=external_url
    )
    crud.create_program(db, program_data)
    return RedirectResponse(url="/admin/programs", status_code=303)

@app.post("/admin/programs/delete/{program_id}")
def admin_delete_program(program_id: int, db: Session = Depends(get_db)):
    program = db.query(models.Program).filter(models.Program.id == program_id).first()
    if program:
        db.query(models.Application).filter(models.Application.program_id == program_id).delete()
        db.delete(program)
        db.commit()
    return RedirectResponse(url="/admin/programs", status_code=303)


@app.get("/admin/export-csv")
def export_csv(db: Session = Depends(get_db)):
    applications = crud.get_applications(db)
    output = io.StringIO()
    writer = csv.writer(output, delimiter=';', quoting=csv.QUOTE_MINIMAL)
    
    writer.writerow(['ID', 'Дата', 'Фамилия', 'Имя', 'Email', 'Телефон', 'Программа', 'Статус'])

    for app in applications:
        writer.writerow([
            app.id, 
            app.created_at, 
            app.listener.last_name, 
            app.listener.first_name, 
            app.listener.email,
            app.listener.phone or '',
            app.program.name,
            app.status
        ])
    content = output.getvalue().encode('utf-8-sig')
    
    return StreamingResponse(
        iter([content]), 
        media_type="text/csv", 
        headers={"Content-Disposition": "attachment; filename=applications_export.csv"}
    )

@app.post("/api/programs/", response_model=schemas.ProgramOut)
def create_program(data: schemas.ProgramCreate, db: Session = Depends(get_db)):
    return crud.create_program(db, data)

@app.get("/api/programs/", response_model=list[schemas.ProgramOut])
def list_programs(db: Session = Depends(get_db)):
    return crud.get_programs(db)

@app.post("/api/listeners/", response_model=schemas.ListenerOut)
def create_listener_api(data: schemas.ListenerCreate, db: Session = Depends(get_db)):
    existing = db.query(models.Listener).filter(models.Listener.email == data.email).first()
    if existing:
        raise HTTPException(status_code=400, detail="Слушатель с таким email уже существует")
    return crud.create_listener(db, data)

@app.get("/api/listeners/", response_model=list[schemas.ListenerOut])
def list_listeners(db: Session = Depends(get_db)):
    return crud.get_listeners(db)

@app.post("/api/applications/", response_model=schemas.ApplicationOut)
def create_application_api(data: schemas.ApplicationCreate, db: Session = Depends(get_db)):
    return crud.create_application(db, data)

@app.get("/api/applications/", response_model=list[schemas.ApplicationOut])
def list_applications(db: Session = Depends(get_db)):
    return crud.get_applications(db)

@app.patch("/api/applications/{application_id}/status")
def update_status(application_id: int, status: str, db: Session = Depends(get_db)):
    return crud.update_application_status(db, application_id, status)