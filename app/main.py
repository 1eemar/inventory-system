from fastapi import FastAPI, Request, Depends, Form, UploadFile, File
from fastapi.responses import HTMLResponse, RedirectResponse
from fastapi.templating import Jinja2Templates
from starlette.middleware.sessions import SessionMiddleware
from sqlalchemy.orm import Session
from sqlalchemy import func
from .database import Base, engine, SessionLocal
from .models import User, Item, MRIS, MRISItem, MRR, MRRItem
from .auth import hash_password, authenticate_user
import csv
from datetime import datetime


# --------------------------------------------------
# App Setup
# --------------------------------------------------

app = FastAPI()
app.add_middleware(SessionMiddleware, secret_key="super-secret-key")

templates = Jinja2Templates(directory="app/templates")

Base.metadata.create_all(bind=engine)


# --------------------------------------------------
# Database Dependency
# --------------------------------------------------

def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


# --------------------------------------------------
# Utility
# --------------------------------------------------

def safe_float(value):
    if not value:
        return 0.0
    value = str(value).strip()
    if value in ["-", ""]:
        return 0.0
    try:
        return float(value)
    except ValueError:
        return 0.0


def require_login(request: Request):
    if "user_id" not in request.session:
        return False
    return True


# --------------------------------------------------
# Create Default Admin (ONLY ONCE)
# --------------------------------------------------

@app.on_event("startup")
def create_default_admin():
    db = SessionLocal()
    existing = db.query(User).filter(User.username == "admin").first()

    if not existing:
        admin = User(
            username="admin",
            password=hash_password("admin123"),
            role="admin"
        )
        db.add(admin)
        db.commit()

    db.close()


# --------------------------------------------------
# Authentication
# --------------------------------------------------

@app.get("/", response_class=HTMLResponse)
def login_page(request: Request):
    return templates.TemplateResponse("login.html", {"request": request})

def require_admin(request: Request):
    if request.session.get("role") != "admin":
        return False
    return True

@app.post("/login")
def login(request: Request,
          username: str = Form(...),
          password: str = Form(...),
          db: Session = Depends(get_db)):

    user = authenticate_user(db, username, password)

    if not user:
        return templates.TemplateResponse(
            "login.html",
            {"request": request, "error": "Invalid credentials"}
        )

    request.session["user_id"] = user.id
    request.session["username"] = user.username
    request.session["role"] = user.role   # 🔥 ADD THIS

    return RedirectResponse("/dashboard", status_code=302)

@app.get("/register-user", response_class=HTMLResponse)
def register_page(request: Request):
    if request.session.get("role") != "admin":
        return RedirectResponse("/dashboard", status_code=302)

    return templates.TemplateResponse("register_user.html", {"request": request})

@app.post("/register-user")
def register_user(
    request: Request,
    username: str = Form(...),
    password: str = Form(...),
    role: str = Form(...),
    db: Session = Depends(get_db)
):

    if request.session.get("role") != "admin":
        return RedirectResponse("/dashboard", status_code=302)

    existing = db.query(User).filter(User.username == username).first()
    if existing:
        return RedirectResponse("/register-user", status_code=302)

    new_user = User(
        username=username,
        password=hash_password(password),
        role=role
    )

    db.add(new_user)
    db.commit()

    return RedirectResponse("/users", status_code=302)

@app.get("/users", response_class=HTMLResponse)
def manage_users(request: Request, db: Session = Depends(get_db)):

    if not require_login(request) or not require_admin(request):
        return RedirectResponse("/dashboard", status_code=302)

    users = db.query(User).all()

    return templates.TemplateResponse(
        "users.html",
        {"request": request, "users": users}
    )

@app.post("/users")
def create_user(
    request: Request,
    username: str = Form(...),
    password: str = Form(...),
    role: str = Form(...),
    db: Session = Depends(get_db)
):

    if not require_login(request) or not require_admin(request):
        return RedirectResponse("/dashboard", status_code=302)

    existing = db.query(User).filter(User.username == username).first()

    if existing:
        return RedirectResponse("/users", status_code=302)

    new_user = User(
        username=username,
        password=hash_password(password),
        role=role
    )

    db.add(new_user)
    db.commit()

    return RedirectResponse("/users", status_code=302)


@app.get("/logout")
def logout(request: Request):
    request.session.clear()
    return RedirectResponse("/", status_code=302)


# --------------------------------------------------
# Dashboard
# --------------------------------------------------

@app.get("/dashboard", response_class=HTMLResponse)
def dashboard(request: Request, db: Session = Depends(get_db)):

    if not require_login(request):
        return RedirectResponse("/", status_code=302)

    total_items = db.query(Item).count()
    total_stock = db.query(func.sum(Item.current_stock)).scalar() or 0

    monthly_data = (
        db.query(
            func.strftime("%Y-%m", MRIS.date).label("month"),
            func.sum(MRISItem.quantity).label("total_qty")
        )
        .join(MRISItem, MRIS.id == MRISItem.mris_id)
        .group_by("month")
        .order_by("month")
        .all()
    )


    months = [row.month for row in monthly_data]
    totals = [row.total_qty for row in monthly_data]

    return templates.TemplateResponse(
        "dashboard.html",
        {
            "request": request,
            "total_items": total_items,
            "total_stock": total_stock,
            "months": months,
            "totals": totals
        }
    )


# --------------------------------------------------
# Items
# --------------------------------------------------

@app.get("/items", response_class=HTMLResponse)
def list_items(
    request: Request,
    search: str = "",
    filter: str = "",
    sort: str = "name",
    order: str = "asc",
    page: int = 1,
    db: Session = Depends(get_db)
):

    if not require_login(request):
        return RedirectResponse("/", status_code=302)

    per_page = 10
    query = db.query(Item)

    # Search
    if search:
        query = query.filter(Item.name.contains(search))

    # 🔥 DEFAULT: hide zero stock unless filter says otherwise
    if filter == "show_zero":
        pass  # show everything
    else:
        query = query.filter(Item.current_stock > 0)

    # Sorting
    sort_column = {
        "barcode": Item.barcode,
        "name": Item.name,
        "stock": Item.current_stock,
        "uom": Item.unit_of_measure
    }.get(sort, Item.name)

    if order == "desc":
        query = query.order_by(sort_column.desc())
    else:
        query = query.order_by(sort_column.asc())

    total_items = query.count()
    total_pages = (total_items + per_page - 1) // per_page

    items = query.offset((page - 1) * per_page).limit(per_page).all()

    return templates.TemplateResponse(
        "items.html",
        {
            "request": request,
            "items": items,
            "search": search,
            "filter": filter,
            "sort": sort,
            "order": order,
            "page": page,
            "total_pages": total_pages
        }
    )


# --------------------------------------------------
# CSV Upload
# --------------------------------------------------

@app.get("/upload")
def upload_page(request: Request):
    if request.session.get("role") != "admin":
        return RedirectResponse("/dashboard", status_code=302)

    return templates.TemplateResponse("upload.html", {"request": request})


@app.post("/upload")
def upload_csv(
    request: Request,
    file: UploadFile = File(...),
    db: Session = Depends(get_db)
):

    if not require_login(request):
        return RedirectResponse("/", status_code=302)

    contents = file.file.read().decode("utf-8").splitlines()
    reader = csv.DictReader(contents)

    for row in reader:
        barcode = (row.get("Barcode") or "").strip()

        if not barcode:
            continue

        existing_item = db.query(Item).filter(Item.barcode == barcode).first()

        opening_qty = safe_float(row.get("Opening Qty"))
        opening_cost = safe_float(row.get("Opening Unit Cost"))

        if existing_item:
            existing_item.current_stock += opening_qty
        else:
            new_item = Item(
                barcode=barcode,
                name=(row.get("Name") or "").strip(),
                unit_of_measure=(row.get("Unit of measure") or "").strip(),
                opening_unit_cost=opening_cost,
                current_stock=opening_qty
            )
            db.add(new_item)

    db.commit()
    return RedirectResponse("/dashboard", status_code=302)

# --------------------------------------------------
# CRUD for Items
# --------------------------------------------------

@app.get("/items/create", response_class=HTMLResponse)
def create_item_page(request: Request):
    if not require_login(request):
        return RedirectResponse("/", status_code=302)

    return templates.TemplateResponse("item_form.html", {
        "request": request,
        "item": None
    })

@app.post("/items/create")
def create_item(
    request: Request,
    barcode: str = Form(...),
    name: str = Form(...),
    subclass: str = Form(""),
    gl_account: str = Form(""),
    default_location: str = Form(""),
    unit_of_measure: str = Form(""),
    db: Session = Depends(get_db)
):

    if not require_login(request):
        return RedirectResponse("/", status_code=302)

    existing = db.query(Item).filter(Item.barcode == barcode).first()
    if existing:
        return RedirectResponse("/items", status_code=302)

    new_item = Item(
        barcode=barcode,
        name=name,
        subclass=subclass,
        gl_account=gl_account,
        default_location=default_location,
        unit_of_measure=unit_of_measure,
        current_stock=0
    )

    db.add(new_item)
    db.commit()

    return RedirectResponse("/items", status_code=302)

@app.get("/items/edit/{item_id}", response_class=HTMLResponse)
def edit_item_page(item_id: int, request: Request, db: Session = Depends(get_db)):

    if not require_login(request):
        return RedirectResponse("/", status_code=302)

    if request.session.get("role") != "admin":
        return RedirectResponse("/items", status_code=302)

    item = db.query(Item).filter(Item.id == item_id).first()

    return templates.TemplateResponse("item_form.html", {
        "request": request,
        "item": item
    })

@app.post("/items/edit/{item_id}")
def update_item(
    item_id: int,
    request: Request,
    barcode: str = Form(...),
    name: str = Form(...),
    subclass: str = Form(""),
    gl_account: str = Form(""),
    default_location: str = Form(""),
    unit_of_measure: str = Form(""),
    db: Session = Depends(get_db)
):

    if not require_login(request):
        return RedirectResponse("/", status_code=302)

    if request.session.get("role") != "admin":
        return RedirectResponse("/items", status_code=302)

    item = db.query(Item).filter(Item.id == item_id).first()

    item.barcode = barcode
    item.name = name
    item.subclass = subclass
    item.gl_account = gl_account
    item.default_location = default_location
    item.unit_of_measure = unit_of_measure

    db.commit()

    return RedirectResponse("/items", status_code=302)

@app.get("/items/delete/{item_id}")
def delete_item(item_id: int, request: Request, db: Session = Depends(get_db)):

    if not require_login(request):
        return RedirectResponse("/", status_code=302)

    if request.session.get("role") != "admin":
        return RedirectResponse("/items", status_code=302)

    item = db.query(Item).filter(Item.id == item_id).first()

    if item and item.current_stock == 0:
        db.delete(item)
        db.commit()

    return RedirectResponse("/items", status_code=302)

# --------------------------------------------------
# MIRS (Issue Stock - OUT)
# --------------------------------------------------

@app.get("/mirs", response_class=HTMLResponse)
def mirs_page(request: Request, db: Session = Depends(get_db)):

    if not require_login(request):
        return RedirectResponse("/", status_code=302)

    db_items = (
        db.query(Item)
        .filter(Item.current_stock > 0)
        .order_by(Item.name.asc())
        .all()
    )

    # Convert SQLAlchemy objects → dict
    items = [
        {
            "id": item.id,
            "barcode": item.barcode,
            "name": item.name,
            "current_stock": item.current_stock
        }
        for item in db_items
    ]

    return templates.TemplateResponse(
        "mirs.html",
        {"request": request, "items": items}
    )
    

@app.post("/mirs")
def process_mirs(
    request: Request,
    cost_center: str = Form(...),
    end_user: str = Form(...),
    reference: str = Form(""),
    item_id: list[int] = Form(...),
    quantity: list[float] = Form(...),
    unit_cost: list[float] = Form(...),
    db: Session = Depends(get_db)
):

    if not require_login(request):
        return RedirectResponse("/", status_code=302)

    # Generate MRIS Number
    mris_number = f"MRIS-{datetime.utcnow().strftime('%Y%m%d%H%M%S')}"

    mris = MRIS(
        mris_number=mris_number,
        cost_center=cost_center,
        end_user=end_user,
        reference=reference,
        created_by=request.session["user_id"]
    )

    db.add(mris)
    db.commit()
    db.refresh(mris)

    # Save line items
    for i in range(len(item_id)):
        item = db.query(Item).filter(Item.id == item_id[i]).first()

        if not item:
            continue

        if item.current_stock < quantity[i]:
            continue

        total = quantity[i] * unit_cost[i]

        item.current_stock -= quantity[i]

        line = MRISItem(
            mris_id=mris.id,
            item_id=item.id,
            quantity=quantity[i],
            unit_cost=unit_cost[i],
            total_amount=total
        )

        db.add(line)

    db.commit()

    return RedirectResponse(f"/mirs-slip/{mris.id}", status_code=302)

@app.get("/mirs-slip/{mris_id}", response_class=HTMLResponse)
def print_mirs(mris_id: int, request: Request, db: Session = Depends(get_db)):

    mris = db.query(MRIS).filter(MRIS.id == mris_id).first()

    return templates.TemplateResponse(
        "mirs_slip.html",
        {"request": request, "mris": mris}
    )


# --------------------------------------------------
# Monthly report and analytics can be added here in the future
# --------------------------------------------------

@app.get("/items/history/{item_id}", response_class=HTMLResponse)
def item_history(item_id: int, request: Request, db: Session = Depends(get_db)):

    if not require_login(request):
        return RedirectResponse("/", status_code=302)

    item = db.query(Item).filter(Item.id == item_id).first()

    if not item:
        return RedirectResponse("/items", status_code=302)

    # OUT movements (MRIS)
    mris_lines = (
        db.query(MRISItem)
        .join(MRIS)
        .filter(MRISItem.item_id == item_id)
        .all()
    )

    # IN movements (MRR)
    mrr_lines = (
        db.query(MRRItem)
        .join(MRR)
        .filter(MRRItem.item_id == item_id)
        .all()
    )

    history = []

    for line in mris_lines:
        history.append({
            "date": line.mris.created_at,
            "doc": line.mris.mris_number,
            "type": "OUT",
            "qty": line.quantity,
            "unit_cost": line.unit_cost,
            "total": line.total_amount,
            "user": line.mris.user.username
        })

    for line in mrr_lines:
        history.append({
            "date": line.mrr.created_at,
            "doc": line.mrr.mrr_number,
            "type": "IN",
            "qty": line.quantity,
            "unit_cost": line.unit_cost,
            "total": line.total_amount,
            "user": line.mrr.user.username
        })

    # Sort by date descending
    history = sorted(history, key=lambda x: x["date"], reverse=True)

    return templates.TemplateResponse(
        "item_history.html",
        {
            "request": request,
            "item": item,
            "history": history
        }
    )

@app.get("/stock-ledger", response_class=HTMLResponse)
def stock_ledger(request: Request, db: Session = Depends(get_db)):

    if not require_login(request):
        return RedirectResponse("/", status_code=302)

    ledger = []

    # MRIS (OUT)
    mris_lines = (
        db.query(MRISItem)
        .join(MRIS)
        .join(Item)
        .all()
    )

    for line in mris_lines:
        ledger.append({
            "date": line.mris.created_at,
            "doc": line.mris.mris_number,
            "type": "OUT",
            "item": line.item.name,
            "qty": line.quantity,
            "unit_cost": line.unit_cost,
            "total": line.total_amount,
            "user": line.mris.user.username
        })

    # MRR (IN)
    mrr_lines = (
        db.query(MRRItem)
        .join(MRR)
        .join(Item)
        .all()
    )

    for line in mrr_lines:
        ledger.append({
            "date": line.mrr.created_at,
            "doc": line.mrr.mrr_number,
            "type": "IN",
            "item": line.item.name,
            "qty": line.quantity,
            "unit_cost": line.unit_cost,
            "total": line.total_amount,
            "user": line.mrr.user.username
        })

    # Sort newest first
    ledger = sorted(ledger, key=lambda x: x["date"], reverse=True)

    return templates.TemplateResponse(
        "stock_ledger.html",
        {
            "request": request,
            "ledger": ledger
        }
    )

@app.get("/monthly-usage", response_class=HTMLResponse)
def monthly_usage(request: Request, db: Session = Depends(get_db)):

    if not require_login(request):
        return RedirectResponse("/", status_code=302)

    results = (
        db.query(
            func.strftime("%Y-%m", MRIS.date).label("month"),
            func.sum(MRISItem.quantity).label("total_qty")
        )
        .join(MRISItem, MRIS.id == MRISItem.mris_id)
        .group_by("month")
        .order_by("month")
        .all()
    )

    return templates.TemplateResponse(
        "monthly_usage.html",
        {
            "request": request,
            "results": results
        }
    )

# --------------------------------------------------
# MRR (Receive Stock - IN)
# --------------------------------------------------


@app.get("/mrr", response_class=HTMLResponse)
def mrr_page(request: Request, db: Session = Depends(get_db)):

    if not require_login(request):
        return RedirectResponse("/", status_code=302)

    db_items = db.query(Item).order_by(Item.name.asc()).all()

    items = [
        {
            "id": item.id,
            "barcode": item.barcode,
            "name": item.name,
            "current_stock": item.current_stock
        }
        for item in db_items
    ]

    return templates.TemplateResponse(
        "mrr.html",
        {"request": request, "items": items}
    )


@app.post("/mrr")
def receive_stock(
    request: Request,
    supplier: str = Form(...),
    reference: str = Form(""),
    item_id: list[int] = Form(...),
    quantity: list[float] = Form(...),
    unit_cost: list[float] = Form(...),
    db: Session = Depends(get_db)
):

    if not require_login(request):
        return RedirectResponse("/", status_code=302)

    mrr_number = f"MRR-{datetime.utcnow().strftime('%Y%m%d%H%M%S')}"

    mrr = MRR(
        mrr_number=mrr_number,
        supplier=supplier,
        reference=reference,
        created_by=request.session["user_id"]
    )

    db.add(mrr)
    db.commit()
    db.refresh(mrr)

    for i in range(len(item_id)):

        item = db.query(Item).filter(Item.id == item_id[i]).first()

        if not item:
            continue

        total = quantity[i] * unit_cost[i]

        item.current_stock += quantity[i]

        line = MRRItem(
            mrr_id=mrr.id,
            item_id=item.id,
            quantity=quantity[i],
            unit_cost=unit_cost[i],
            total_amount=total
        )

        db.add(line)

    db.commit()

    return RedirectResponse("/dashboard", status_code=302)