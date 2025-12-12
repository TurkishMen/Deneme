from fastapi import FastAPI, APIRouter, HTTPException, Depends, status, UploadFile, File, Form
from fastapi.security import HTTPBearer, HTTPAuthorizationCredentials
from dotenv import load_dotenv
from starlette.middleware.cors import CORSMiddleware
from motor.motor_asyncio import AsyncIOMotorClient
import os
import logging
from pathlib import Path
from pydantic import BaseModel, Field, ConfigDict, EmailStr
from typing import List, Optional, Dict, Any
import uuid
from datetime import datetime, timezone, timedelta
from passlib.context import CryptContext
from jose import JWTError, jwt
import aiofiles
from enum import Enum


ROOT_DIR = Path(__file__).parent
load_dotenv(ROOT_DIR / '.env')

# MongoDB connection
mongo_url = os.environ['MONGO_URL']
client = AsyncIOMotorClient(mongo_url)
db = client[os.environ['DB_NAME']]

# Security
pwd_context = CryptContext(schemes=["bcrypt"], deprecated="auto")
SECRET_KEY = os.environ.get("SECRET_KEY", "garenashop-secret-key-change-in-production")
ALGORITHM = "HS256"
ACCESS_TOKEN_EXPIRE_MINUTES = 60 * 24 * 7  # 7 days

security = HTTPBearer()

# Create uploads directory
UPLOADS_DIR = ROOT_DIR / "uploads"
UPLOADS_DIR.mkdir(exist_ok=True)
(UPLOADS_DIR / "payment_proofs").mkdir(exist_ok=True)
(UPLOADS_DIR / "tickets").mkdir(exist_ok=True)

# Enums
class UserRole(str, Enum):
    admin = "admin"
    staff = "staff"
    distributor = "distributor"
    user = "user"

class OrderStatus(str, Enum):
    pending = "pending"
    approved = "approved"
    rejected = "rejected"
    delivered = "delivered"

class EpinStatus(str, Enum):
    unused = "unused"
    used = "used"
    refunded = "refunded"

# Pydantic Models
class User(BaseModel):
    model_config = ConfigDict(extra="ignore")
    id: str = Field(default_factory=lambda: str(uuid.uuid4()))
    email: EmailStr
    full_name: str
    role: UserRole = UserRole.user
    is_banned: bool = False
    created_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))

class UserCreate(BaseModel):
    email: EmailStr
    password: str
    full_name: str

class UserLogin(BaseModel):
    email: EmailStr
    password: str

class Token(BaseModel):
    access_token: str
    token_type: str
    user: User

class Category(BaseModel):
    model_config = ConfigDict(extra="ignore")
    id: str = Field(default_factory=lambda: str(uuid.uuid4()))
    name_az: str
    name_en: str
    name_ru: str
    name_tr: str
    slug: str
    is_active: bool = True
    created_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))

class CategoryCreate(BaseModel):
    name_az: str
    name_en: str
    name_ru: str
    name_tr: str
    slug: str

class CategoryUpdate(BaseModel):
    name_az: Optional[str] = None
    name_en: Optional[str] = None
    name_ru: Optional[str] = None
    name_tr: Optional[str] = None
    slug: Optional[str] = None
    is_active: Optional[bool] = None

class Product(BaseModel):
    model_config = ConfigDict(extra="ignore")
    id: str = Field(default_factory=lambda: str(uuid.uuid4()))
    name_az: str
    name_en: str
    name_ru: str
    name_tr: str
    description_az: str
    description_en: str
    description_ru: str
    description_tr: str
    price: float
    distributor_price: Optional[float] = None
    category_id: str
    image_url: Optional[str] = None
    is_active: bool = True
    stock_count: int = 0
    created_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))

class ProductCreate(BaseModel):
    name_az: str
    name_en: str
    name_ru: str
    name_tr: str
    description_az: str
    description_en: str
    description_ru: str
    description_tr: str
    price: float
    distributor_price: Optional[float] = None
    category_id: str
    image_url: Optional[str] = None

class ProductUpdate(BaseModel):
    name_az: Optional[str] = None
    name_en: Optional[str] = None
    name_ru: Optional[str] = None
    name_tr: Optional[str] = None
    description_az: Optional[str] = None
    description_en: Optional[str] = None
    description_ru: Optional[str] = None
    description_tr: Optional[str] = None
    price: Optional[float] = None
    distributor_price: Optional[float] = None
    category_id: Optional[str] = None
    image_url: Optional[str] = None
    is_active: Optional[bool] = None

class Epin(BaseModel):
    model_config = ConfigDict(extra="ignore")
    id: str = Field(default_factory=lambda: str(uuid.uuid4()))
    product_id: str
    code: str
    status: EpinStatus = EpinStatus.unused
    order_id: Optional[str] = None
    used_at: Optional[datetime] = None
    created_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))

class EpinCreate(BaseModel):
    product_id: str
    code: str

class Order(BaseModel):
    model_config = ConfigDict(extra="ignore")
    id: str = Field(default_factory=lambda: str(uuid.uuid4()))
    user_id: str
    total_amount: float
    status: OrderStatus = OrderStatus.pending
    payment_proof_url: Optional[str] = None
    items: List[Dict[str, Any]] = []
    epins_delivered: List[str] = []
    created_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    updated_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))

class OrderCreate(BaseModel):
    items: List[Dict[str, Any]]  # [{"product_id": str, "quantity": int, "price": float}]

class Settings(BaseModel):
    model_config = ConfigDict(extra="ignore")
    id: str = "global_settings"
    site_name_az: str = "GarenaShop.az"
    site_name_en: str = "GarenaShop.az"
    site_name_ru: str = "GarenaShop.az"
    site_name_tr: str = "GarenaShop.az"
    logo_url: Optional[str] = None
    footer_text_az: str = "© 2025 GarenaShop.az. Bütün hüquqlar qorunur."
    footer_text_en: str = "© 2025 GarenaShop.az. All rights reserved."
    footer_text_ru: str = "© 2025 GarenaShop.az. Все права защищены."
    footer_text_tr: str = "© 2025 GarenaShop.az. Tüm hakları saklıdır."
    whatsapp_number: str = "+994559320401"
    contact_email: str = "ibrahimlinazir00@gmail.com"
    payment_instructions_az: str = "Kartdan-karta ödəniş edin və çəkinizi yükləyin."
    payment_instructions_en: str = "Make card-to-card payment and upload your receipt."
    payment_instructions_ru: str = "Произведите оплату с карты на карту и загрузите чек."
    payment_instructions_tr: str = "Karttan karta ödeme yapın ve dekontunuzu yükleyin."
    updated_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))

class SettingsUpdate(BaseModel):
    site_name_az: Optional[str] = None
    site_name_en: Optional[str] = None
    site_name_ru: Optional[str] = None
    site_name_tr: Optional[str] = None
    logo_url: Optional[str] = None
    footer_text_az: Optional[str] = None
    footer_text_en: Optional[str] = None
    footer_text_ru: Optional[str] = None
    footer_text_tr: Optional[str] = None
    whatsapp_number: Optional[str] = None
    contact_email: Optional[str] = None
    payment_instructions_az: Optional[str] = None
    payment_instructions_en: Optional[str] = None
    payment_instructions_ru: Optional[str] = None
    payment_instructions_tr: Optional[str] = None

# Helper Functions
def hash_password(password: str) -> str:
    return pwd_context.hash(password)

def verify_password(plain_password: str, hashed_password: str) -> bool:
    return pwd_context.verify(plain_password, hashed_password)

def create_access_token(data: dict) -> str:
    to_encode = data.copy()
    expire = datetime.now(timezone.utc) + timedelta(minutes=ACCESS_TOKEN_EXPIRE_MINUTES)
    to_encode.update({"exp": expire})
    encoded_jwt = jwt.encode(to_encode, SECRET_KEY, algorithm=ALGORITHM)
    return encoded_jwt

async def get_current_user(credentials: HTTPAuthorizationCredentials = Depends(security)) -> User:
    try:
        token = credentials.credentials
        payload = jwt.decode(token, SECRET_KEY, algorithms=[ALGORITHM])
        user_id: str = payload.get("sub")
        if user_id is None:
            raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid token")
    except JWTError:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid token")
    
    user_doc = await db.users.find_one({"id": user_id}, {"_id": 0})
    if user_doc is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="User not found")
    
    user = User(**user_doc)
    if user.is_banned:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="User is banned")
    
    return user

async def require_admin(current_user: User = Depends(get_current_user)) -> User:
    if current_user.role not in [UserRole.admin, UserRole.staff]:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Admin access required")
    return current_user

# Create app and router
app = FastAPI()
api_router = APIRouter(prefix="/api")

# Startup event to create default admin
@app.on_event("startup")
async def startup_event():
    # Create default admin if not exists
    admin_email = "ibrahimlinazir00@gmail.com"
    existing_admin = await db.users.find_one({"email": admin_email}, {"_id": 0})
    if not existing_admin:
        admin_user = User(
            email=admin_email,
            full_name="Ibrahim Admin",
            role=UserRole.admin
        )
        admin_dict = admin_user.model_dump()
        admin_dict["password"] = hash_password("ibrahimli2008")
        admin_dict["created_at"] = admin_dict["created_at"].isoformat()
        await db.users.insert_one(admin_dict)
        logger.info(f"Default admin created: {admin_email}")
    
    # Create default settings if not exists
    existing_settings = await db.settings.find_one({"id": "global_settings"}, {"_id": 0})
    if not existing_settings:
        default_settings = Settings()
        settings_dict = default_settings.model_dump()
        settings_dict["updated_at"] = settings_dict["updated_at"].isoformat()
        await db.settings.insert_one(settings_dict)
        logger.info("Default settings created")

# Auth Endpoints
@api_router.post("/auth/register", response_model=Token)
async def register(user_data: UserCreate):
    # Check if email exists
    existing_user = await db.users.find_one({"email": user_data.email}, {"_id": 0})
    if existing_user:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Email already registered")
    
    # Create user
    user = User(
        email=user_data.email,
        full_name=user_data.full_name,
        role=UserRole.user
    )
    user_dict = user.model_dump()
    user_dict["password"] = hash_password(user_data.password)
    user_dict["created_at"] = user_dict["created_at"].isoformat()
    
    await db.users.insert_one(user_dict)
    
    # Create token
    access_token = create_access_token(data={"sub": user.id})
    
    return Token(access_token=access_token, token_type="bearer", user=user)

@api_router.post("/auth/login", response_model=Token)
async def login(user_data: UserLogin):
    # Find user
    user_doc = await db.users.find_one({"email": user_data.email}, {"_id": 0})
    if not user_doc:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid credentials")
    
    # Verify password
    if not verify_password(user_data.password, user_doc["password"]):
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid credentials")
    
    user = User(**user_doc)
    
    if user.is_banned:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="User is banned")
    
    # Create token
    access_token = create_access_token(data={"sub": user.id})
    
    return Token(access_token=access_token, token_type="bearer", user=user)

@api_router.get("/auth/me", response_model=User)
async def get_me(current_user: User = Depends(get_current_user)):
    return current_user

# Category Endpoints
@api_router.get("/categories", response_model=List[Category])
async def get_categories():
    categories = await db.categories.find({}, {"_id": 0}).to_list(1000)
    for cat in categories:
        if isinstance(cat.get("created_at"), str):
            cat["created_at"] = datetime.fromisoformat(cat["created_at"])
    return categories

@api_router.post("/categories", response_model=Category)
async def create_category(category_data: CategoryCreate, _: User = Depends(require_admin)):
    category = Category(**category_data.model_dump())
    cat_dict = category.model_dump()
    cat_dict["created_at"] = cat_dict["created_at"].isoformat()
    await db.categories.insert_one(cat_dict)
    return category

@api_router.put("/categories/{category_id}", response_model=Category)
async def update_category(category_id: str, category_data: CategoryUpdate, _: User = Depends(require_admin)):
    existing = await db.categories.find_one({"id": category_id}, {"_id": 0})
    if not existing:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Category not found")
    
    update_data = {k: v for k, v in category_data.model_dump().items() if v is not None}
    if update_data:
        await db.categories.update_one({"id": category_id}, {"$set": update_data})
    
    updated = await db.categories.find_one({"id": category_id}, {"_id": 0})
    if isinstance(updated.get("created_at"), str):
        updated["created_at"] = datetime.fromisoformat(updated["created_at"])
    return Category(**updated)

@api_router.delete("/categories/{category_id}")
async def delete_category(category_id: str, _: User = Depends(require_admin)):
    result = await db.categories.delete_one({"id": category_id})
    if result.deleted_count == 0:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Category not found")
    return {"message": "Category deleted"}

# Product Endpoints
@api_router.get("/products", response_model=List[Product])
async def get_products(category_id: Optional[str] = None, is_active: Optional[bool] = None):
    query = {}
    if category_id:
        query["category_id"] = category_id
    if is_active is not None:
        query["is_active"] = is_active
    
    products = await db.products.find(query, {"_id": 0}).to_list(1000)
    
    # Update stock count for each product
    for product in products:
        stock_count = await db.epins.count_documents({"product_id": product["id"], "status": "unused"})
        product["stock_count"] = stock_count
        if isinstance(product.get("created_at"), str):
            product["created_at"] = datetime.fromisoformat(product["created_at"])
    
    return products

@api_router.get("/products/{product_id}", response_model=Product)
async def get_product(product_id: str):
    product = await db.products.find_one({"id": product_id}, {"_id": 0})
    if not product:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Product not found")
    
    stock_count = await db.epins.count_documents({"product_id": product_id, "status": "unused"})
    product["stock_count"] = stock_count
    
    if isinstance(product.get("created_at"), str):
        product["created_at"] = datetime.fromisoformat(product["created_at"])
    
    return Product(**product)

@api_router.post("/products", response_model=Product)
async def create_product(product_data: ProductCreate, _: User = Depends(require_admin)):
    product = Product(**product_data.model_dump())
    prod_dict = product.model_dump()
    prod_dict["created_at"] = prod_dict["created_at"].isoformat()
    await db.products.insert_one(prod_dict)
    return product

@api_router.put("/products/{product_id}", response_model=Product)
async def update_product(product_id: str, product_data: ProductUpdate, _: User = Depends(require_admin)):
    existing = await db.products.find_one({"id": product_id}, {"_id": 0})
    if not existing:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Product not found")
    
    update_data = {k: v for k, v in product_data.model_dump().items() if v is not None}
    if update_data:
        await db.products.update_one({"id": product_id}, {"$set": update_data})
    
    updated = await db.products.find_one({"id": product_id}, {"_id": 0})
    stock_count = await db.epins.count_documents({"product_id": product_id, "status": "unused"})
    updated["stock_count"] = stock_count
    
    if isinstance(updated.get("created_at"), str):
        updated["created_at"] = datetime.fromisoformat(updated["created_at"])
    
    return Product(**updated)

@api_router.delete("/products/{product_id}")
async def delete_product(product_id: str, _: User = Depends(require_admin)):
    result = await db.products.delete_one({"id": product_id})
    if result.deleted_count == 0:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Product not found")
    return {"message": "Product deleted"}

# EPIN Endpoints
@api_router.get("/epins", response_model=List[Epin])
async def get_epins(product_id: Optional[str] = None, status_filter: Optional[str] = None, _: User = Depends(require_admin)):
    query = {}
    if product_id:
        query["product_id"] = product_id
    if status_filter:
        query["status"] = status_filter
    
    epins = await db.epins.find(query, {"_id": 0}).to_list(1000)
    for epin in epins:
        if isinstance(epin.get("created_at"), str):
            epin["created_at"] = datetime.fromisoformat(epin["created_at"])
        if isinstance(epin.get("used_at"), str):
            epin["used_at"] = datetime.fromisoformat(epin["used_at"])
    return epins

@api_router.post("/epins", response_model=Epin)
async def create_epin(epin_data: EpinCreate, _: User = Depends(require_admin)):
    epin = Epin(**epin_data.model_dump())
    epin_dict = epin.model_dump()
    epin_dict["created_at"] = epin_dict["created_at"].isoformat()
    if epin_dict.get("used_at"):
        epin_dict["used_at"] = epin_dict["used_at"].isoformat()
    await db.epins.insert_one(epin_dict)
    return epin

@api_router.post("/epins/bulk")
async def create_epins_bulk(product_id: str = Form(...), codes: str = Form(...), _: User = Depends(require_admin)):
    code_list = [code.strip() for code in codes.split("\n") if code.strip()]
    created_count = 0
    
    for code in code_list:
        epin = Epin(product_id=product_id, code=code)
        epin_dict = epin.model_dump()
        epin_dict["created_at"] = epin_dict["created_at"].isoformat()
        if epin_dict.get("used_at"):
            epin_dict["used_at"] = epin_dict["used_at"].isoformat()
        await db.epins.insert_one(epin_dict)
        created_count += 1
    
    return {"message": f"{created_count} EPINs created"}

@api_router.delete("/epins/{epin_id}")
async def delete_epin(epin_id: str, _: User = Depends(require_admin)):
    result = await db.epins.delete_one({"id": epin_id})
    if result.deleted_count == 0:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="EPIN not found")
    return {"message": "EPIN deleted"}

# Order Endpoints
@api_router.get("/orders", response_model=List[Order])
async def get_orders(current_user: User = Depends(get_current_user)):
    query = {}
    if current_user.role == UserRole.user:
        query["user_id"] = current_user.id
    
    orders = await db.orders.find(query, {"_id": 0}).sort("created_at", -1).to_list(1000)
    for order in orders:
        if isinstance(order.get("created_at"), str):
            order["created_at"] = datetime.fromisoformat(order["created_at"])
        if isinstance(order.get("updated_at"), str):
            order["updated_at"] = datetime.fromisoformat(order["updated_at"])
    return orders

@api_router.get("/orders/{order_id}", response_model=Order)
async def get_order(order_id: str, current_user: User = Depends(get_current_user)):
    order = await db.orders.find_one({"id": order_id}, {"_id": 0})
    if not order:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Order not found")
    
    if current_user.role == UserRole.user and order["user_id"] != current_user.id:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Access denied")
    
    if isinstance(order.get("created_at"), str):
        order["created_at"] = datetime.fromisoformat(order["created_at"])
    if isinstance(order.get("updated_at"), str):
        order["updated_at"] = datetime.fromisoformat(order["updated_at"])
    
    return Order(**order)

@api_router.post("/orders", response_model=Order)
async def create_order(order_data: OrderCreate, current_user: User = Depends(get_current_user)):
    # Calculate total
    total = 0
    for item in order_data.items:
        product = await db.products.find_one({"id": item["product_id"]}, {"_id": 0})
        if not product:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"Product {item['product_id']} not found")
        
        # Check stock
        available_stock = await db.epins.count_documents({"product_id": item["product_id"], "status": "unused"})
        if available_stock < item["quantity"]:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=f"Not enough stock for {product['name_en']}")
        
        price = product.get("distributor_price") if current_user.role == UserRole.distributor and product.get("distributor_price") else product["price"]
        item["price"] = price
        total += price * item["quantity"]
    
    order = Order(
        user_id=current_user.id,
        total_amount=total,
        items=order_data.items
    )
    
    order_dict = order.model_dump()
    order_dict["created_at"] = order_dict["created_at"].isoformat()
    order_dict["updated_at"] = order_dict["updated_at"].isoformat()
    
    await db.orders.insert_one(order_dict)
    
    return order

@api_router.post("/orders/{order_id}/upload-payment")
async def upload_payment_proof(order_id: str, file: UploadFile = File(...), current_user: User = Depends(get_current_user)):
    order = await db.orders.find_one({"id": order_id}, {"_id": 0})
    if not order:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Order not found")
    
    if order["user_id"] != current_user.id:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Access denied")
    
    # Save file
    file_extension = file.filename.split(".")[-1] if "." in file.filename else "jpg"
    file_name = f"{order_id}.{file_extension}"
    file_path = UPLOADS_DIR / "payment_proofs" / file_name
    
    async with aiofiles.open(file_path, "wb") as f:
        content = await file.read()
        await f.write(content)
    
    # Update order
    await db.orders.update_one(
        {"id": order_id},
        {"$set": {"payment_proof_url": f"/uploads/payment_proofs/{file_name}"}}
    )
    
    return {"message": "Payment proof uploaded", "file_path": f"/uploads/payment_proofs/{file_name}"}

@api_router.post("/orders/{order_id}/approve")
async def approve_order(order_id: str, _: User = Depends(require_admin)):
    order = await db.orders.find_one({"id": order_id}, {"_id": 0})
    if not order:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Order not found")
    
    if order["status"] != "pending":
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Order already processed")
    
    # Deliver EPINs
    delivered_epins = []
    for item in order["items"]:
        epins = await db.epins.find({"product_id": item["product_id"], "status": "unused"}, {"_id": 0}).limit(item["quantity"]).to_list(item["quantity"])
        
        for epin in epins:
            await db.epins.update_one(
                {"id": epin["id"]},
                {"$set": {
                    "status": "used",
                    "order_id": order_id,
                    "used_at": datetime.now(timezone.utc).isoformat()
                }}
            )
            delivered_epins.append(epin["code"])
    
    # Update order
    await db.orders.update_one(
        {"id": order_id},
        {"$set": {
            "status": "approved",
            "epins_delivered": delivered_epins,
            "updated_at": datetime.now(timezone.utc).isoformat()
        }}
    )
    
    return {"message": "Order approved and EPINs delivered", "epins": delivered_epins}

@api_router.post("/orders/{order_id}/reject")
async def reject_order(order_id: str, _: User = Depends(require_admin)):
    order = await db.orders.find_one({"id": order_id}, {"_id": 0})
    if not order:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Order not found")
    
    await db.orders.update_one(
        {"id": order_id},
        {"$set": {
            "status": "rejected",
            "updated_at": datetime.now(timezone.utc).isoformat()
        }}
    )
    
    return {"message": "Order rejected"}

# User Management Endpoints
@api_router.get("/users", response_model=List[User])
async def get_users(_: User = Depends(require_admin)):
    users = await db.users.find({}, {"_id": 0, "password": 0}).to_list(1000)
    for user in users:
        if isinstance(user.get("created_at"), str):
            user["created_at"] = datetime.fromisoformat(user["created_at"])
    return users

@api_router.put("/users/{user_id}/role")
async def update_user_role(user_id: str, role: UserRole, _: User = Depends(require_admin)):
    result = await db.users.update_one({"id": user_id}, {"$set": {"role": role}})
    if result.matched_count == 0:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="User not found")
    return {"message": "Role updated"}

@api_router.put("/users/{user_id}/ban")
async def ban_user(user_id: str, is_banned: bool, _: User = Depends(require_admin)):
    result = await db.users.update_one({"id": user_id}, {"$set": {"is_banned": is_banned}})
    if result.matched_count == 0:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="User not found")
    return {"message": f"User {'banned' if is_banned else 'unbanned'}"}

# Settings Endpoints
@api_router.get("/settings", response_model=Settings)
async def get_settings():
    settings = await db.settings.find_one({"id": "global_settings"}, {"_id": 0})
    if not settings:
        settings = Settings().model_dump()
        settings["updated_at"] = settings["updated_at"].isoformat()
        await db.settings.insert_one(settings)
    
    if isinstance(settings.get("updated_at"), str):
        settings["updated_at"] = datetime.fromisoformat(settings["updated_at"])
    
    return Settings(**settings)

@api_router.put("/settings", response_model=Settings)
async def update_settings(settings_data: SettingsUpdate, _: User = Depends(require_admin)):
    update_data = {k: v for k, v in settings_data.model_dump().items() if v is not None}
    if update_data:
        update_data["updated_at"] = datetime.now(timezone.utc).isoformat()
        await db.settings.update_one({"id": "global_settings"}, {"$set": update_data}, upsert=True)
    
    updated = await db.settings.find_one({"id": "global_settings"}, {"_id": 0})
    if isinstance(updated.get("updated_at"), str):
        updated["updated_at"] = datetime.fromisoformat(updated["updated_at"])
    
    return Settings(**updated)

# Include router
app.include_router(api_router)

# CORS
app.add_middleware(
    CORSMiddleware,
    allow_credentials=True,
    allow_origins=os.environ.get('CORS_ORIGINS', '*').split(','),
    allow_methods=["*"],
    allow_headers=["*"],
)

# Logging
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(name)s - %(levelname)s - %(message)s'
)
logger = logging.getLogger(__name__)

@app.on_event("shutdown")
async def shutdown_db_client():
    client.close()
