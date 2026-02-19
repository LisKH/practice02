from flask import Flask, render_template, request, redirect, url_for, session, flash, jsonify
import psycopg2
from psycopg2.extras import RealDictCursor
import os
import base64
from datetime import datetime
from werkzeug.utils import secure_filename

app = Flask(__name__)
app.secret_key = 'dev-secret-key-12345'


DB_HOST = 'localhost'
DB_NAME = 'ArleRose3'
DB_USER = 'postgres'
DB_PASS = '1234'
DB_PORT = '5432'

UPLOAD_FOLDER = 'static/images'
ALLOWED_EXTENSIONS = {'png', 'jpg', 'jpeg', 'gif'}

app.config['UPLOAD_FOLDER'] = UPLOAD_FOLDER
os.makedirs(UPLOAD_FOLDER, exist_ok=True)


def get_db_connection():
    conn = psycopg2.connect(
        host=DB_HOST,
        database=DB_NAME,
        user=DB_USER,
        password=DB_PASS,
        port=DB_PORT
    )
    conn.autocommit = True
    return conn


@app.template_filter('b64encode')
def b64encode_filter(data):
    if data:
        try:
            return base64.b64encode(data).decode('utf-8')
        except:
            return ''
    return ''


def allowed_file(filename):
    return '.' in filename and filename.rsplit('.', 1)[1].lower() in ALLOWED_EXTENSIONS


@app.template_filter('now')
def now_filter():
    from datetime import datetime
    return datetime.now()


# ========== ИНИЦИАЛИЗАЦИЯ БД ==========
def init_db():
    conn = get_db_connection()
    cur = conn.cursor()

    try:
        cur.execute("""
            ALTER TABLE product ALTER COLUMN productphoto DROP NOT NULL
        """)
        print("✅ Убрано ограничение NOT NULL с productphoto")
    except:
        pass

    try:
        cur.execute("""
            SELECT column_name 
            FROM information_schema.columns 
            WHERE table_name='product' AND column_name='image_path'
        """)
        if not cur.fetchone():
            cur.execute("ALTER TABLE product ADD COLUMN image_path VARCHAR(500)")
            print("✅ Добавлена колонка image_path")
    except:
        pass

    # Добавляем колонки в orders если их нет
    try:
        cur.execute("ALTER TABLE orders ADD COLUMN IF NOT EXISTS user_id INTEGER REFERENCES users(userid)")
        cur.execute("ALTER TABLE orders ADD COLUMN IF NOT EXISTS total_amount NUMERIC(19,4)")
        cur.execute("ALTER TABLE orders ADD COLUMN IF NOT EXISTS created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP")
        print("Обновлена таблица orders")
    except:
        pass

    cur.close()
    conn.close()
    print("Инициализация БД завершена")


# ========== АВТОРИЗАЦИЯ ==========
@app.route('/', methods=['GET', 'POST'])
def login():
    if request.method == 'POST':
        login_user = request.form.get('login')
        password = request.form.get('password')

        conn = get_db_connection()
        cur = conn.cursor(cursor_factory=RealDictCursor)

        cur.execute("""
            SELECT u.*, r.rolename 
            FROM users u 
            LEFT JOIN roles r ON u.userrole = r.roleid 
            WHERE userlogin = %s AND userpassword = %s
        """, (login_user, password))

        user = cur.fetchone()
        cur.close()
        conn.close()

        if user:
            session['user_id'] = user['userid']
            session['user_login'] = user['userlogin']
            session['user_role'] = user['userrole']
            session['user_role_name'] = user['rolename']
            session[
                'user_name'] = f"{user['usersurname'] or ''} {user['username'] or ''} {user['userpatronymic'] or ''}".strip()
            # Инициализируем корзину
            session['cart'] = []
            flash('Добро пожаловать!', 'success')
            return redirect(url_for('products'))
        else:
            flash('Неверный логин или пароль', 'error')

    return render_template('login.html')


@app.route('/guest')
def guest_login():
    session['user_id'] = None
    session['user_login'] = 'Гость'
    session['user_role'] = 0
    session['user_role_name'] = 'Гость'
    session['user_name'] = 'Гость'
    session['cart'] = []  # Пустая корзина для гостя
    flash(' Вы вошли как гость', 'info')
    return redirect(url_for('products'))


@app.route('/logout')
def logout():
    session.clear()
    flash(' Вы вышли из системы', 'info')
    return redirect(url_for('login'))


# ========== ТОВАРЫ ==========
@app.route('/products')
def products():
    if 'user_role' not in session:
        return redirect(url_for('login'))

    search = request.args.get('search', '')
    supplier = request.args.get('supplier', 'all')
    sort = request.args.get('sort', 'name_asc')

    conn = get_db_connection()
    cur = conn.cursor(cursor_factory=RealDictCursor)

    query = "SELECT * FROM product WHERE 1=1"
    params = []

    if search:
        query += " AND (productname ILIKE %s OR productdescription ILIKE %s OR productmanufacturer ILIKE %s)"
        search_param = f"%{search}%"
        params.extend([search_param, search_param, search_param])

    if supplier != 'all':
        query += " AND productmanufacturer = %s"
        params.append(supplier)

    if sort == 'quantity_asc':
        query += " ORDER BY productquantityinstock ASC"
    elif sort == 'quantity_desc':
        query += " ORDER BY productquantityinstock DESC"
    elif sort == 'price_asc':
        query += " ORDER BY productcost ASC"
    elif sort == 'price_desc':
        query += " ORDER BY productcost DESC"
    elif sort == 'name_asc':
        query += " ORDER BY productname ASC"
    elif sort == 'name_desc':
        query += " ORDER BY productname DESC"
    else:
        query += " ORDER BY productname ASC"

    cur.execute(query, params)
    products_list = cur.fetchall()

    cur.execute(
        "SELECT DISTINCT productmanufacturer FROM product WHERE productmanufacturer IS NOT NULL ORDER BY productmanufacturer")
    suppliers = [row['productmanufacturer'] for row in cur.fetchall()]

    cur.close()
    conn.close()

    return render_template('products.html',
                           products=products_list,
                           suppliers=suppliers,
                           search=search,
                           selected_supplier=supplier,
                           selected_sort=sort)


# ========== КОРЗИНА (В SESSION) ==========

# Добавление в корзину
@app.route('/cart/add/<product_article>')
def add_to_cart(product_article):
    if 'user_id' not in session:
        flash('❌ Войдите в систему, чтобы добавлять товары в корзину', 'error')
        return redirect(url_for('login'))

    # Инициализируем корзину если её нет
    if 'cart' not in session:
        session['cart'] = []

    # Ищем товар в корзине
    found = False
    for item in session['cart']:
        if item['article'] == product_article:
            item['quantity'] += 1
            found = True
            break

    if not found:
        # Получаем информацию о товаре из БД
        conn = get_db_connection()
        cur = conn.cursor(cursor_factory=RealDictCursor)
        cur.execute("SELECT * FROM product WHERE productarticlenumber = %s", (product_article,))
        product = cur.fetchone()
        cur.close()
        conn.close()

        if product:
            session['cart'].append({
                'article': product_article,
                'name': product['productname'],
                'price': float(product['productcost']),
                'discount': product['productdiscountamount'] or 0,
                'quantity': 1,
                'image': product['image_path']
            })

    session.modified = True
    flash(f'Товар добавлен в корзину', 'success')
    return redirect(url_for('products'))


# Просмотр корзины
@app.route('/cart')
def view_cart():
    if 'user_id' not in session:
        flash('Войдите в систему, чтобы посмотреть корзину', 'error')
        return redirect(url_for('login'))

    cart_items = session.get('cart', [])

    # Считаем итог
    total = 0
    for item in cart_items:
        price = item['price']
        if item['discount'] and item['discount'] > 0:
            price = price * (100 - item['discount']) / 100
        total += price * item['quantity']

    return render_template('cart.html', cart_items=cart_items, total=total)


# Обновление количества
@app.route('/cart/update/<article>', methods=['POST'])
def update_cart(article):
    if 'user_id' not in session:
        return redirect(url_for('login'))

    quantity = int(request.form.get('quantity', 1))

    if quantity <= 0:
        return redirect(url_for('remove_from_cart', article=article))

    for item in session['cart']:
        if item['article'] == article:
            item['quantity'] = quantity
            break

    session.modified = True
    return redirect(url_for('view_cart'))


# Удаление из корзины
@app.route('/cart/remove/<article>')
def remove_from_cart(article):
    if 'user_id' not in session:
        return redirect(url_for('login'))

    session['cart'] = [item for item in session['cart'] if item['article'] != article]
    session.modified = True

    flash('✅ Товар удален из корзины', 'success')
    return redirect(url_for('view_cart'))


# Очистка корзины
@app.route('/cart/clear')
def clear_cart():
    if 'user_id' not in session:
        return redirect(url_for('login'))

    session['cart'] = []
    session.modified = True

    flash('Корзина очищена', 'success')
    return redirect(url_for('view_cart'))


# ========== ОФОРМЛЕНИЕ ЗАКАЗА ==========

@app.route('/checkout', methods=['GET', 'POST'])
def checkout():
    if 'user_id' not in session:
        flash('Войдите в систему для оформления заказа', 'error')
        return redirect(url_for('login'))

    cart_items = session.get('cart', [])

    if not cart_items:
        flash('Корзина пуста', 'error')
        return redirect(url_for('products'))

    if request.method == 'POST':
        # Получаем данные из формы
        pickup_point = request.form.get('pickup_point')
        delivery_date = request.form.get('delivery_date')

        if not pickup_point:
            flash('❌ Выберите пункт выдачи', 'error')
            return redirect(url_for('checkout'))

        conn = get_db_connection()
        cur = conn.cursor()

        # Считаем общую сумму
        total = 0
        for item in cart_items:
            price = item['price']
            if item['discount'] and item['discount'] > 0:
                price = price * (100 - item['discount']) / 100
            total += price * item['quantity']

        # Создаем заказ
        if delivery_date:
            delivery_date = f"{delivery_date} 00:00:00"

        cur.execute("""
            INSERT INTO orders (orderstatus, orderdeliverydate, orderpickuppoint, 
                               user_id, total_amount, created_at)
            VALUES (%s, %s, %s, %s, %s, CURRENT_TIMESTAMP)
            RETURNING orderid
        """, ('Новый', delivery_date, pickup_point, session['user_id'], total))

        order_id = cur.fetchone()[0]

        # Создаем таблицу order_items если её нет
        cur.execute("""
            CREATE TABLE IF NOT EXISTS order_items (
                item_id SERIAL PRIMARY KEY,
                order_id INTEGER REFERENCES orders(orderid) ON DELETE CASCADE,
                product_article VARCHAR(100),
                product_name TEXT,
                quantity INTEGER NOT NULL,
                price NUMERIC(19,4) NOT NULL,
                discount INTEGER DEFAULT 0
            )
        """)

        # Добавляем товары в order_items
        for item in cart_items:
            cur.execute("""
                INSERT INTO order_items (order_id, product_article, product_name, 
                                        quantity, price, discount)
                VALUES (%s, %s, %s, %s, %s, %s)
            """, (order_id, item['article'], item['name'],
                  item['quantity'], item['price'], item['discount']))

        cur.close()
        conn.close()

        # Очищаем корзину
        session['cart'] = []
        session.modified = True

        flash(f'✅ Заказ #{order_id} успешно оформлен!', 'success')
        return redirect(url_for('my_orders'))

    # GET запрос - показываем форму
    # Пункты выдачи
    pickup_points = ['931', '932', '933', '934', '935', '936', '937', '938', '939', '940']

    # Считаем итог
    total = 0
    for item in cart_items:
        price = item['price']
        if item['discount'] and item['discount'] > 0:
            price = price * (100 - item['discount']) / 100
        total += price * item['quantity']

    return render_template('checkout.html',
                           cart_items=cart_items,
                           total=total,
                           pickup_points=pickup_points)


# История заказов пользователя
@app.route('/my_orders')
def my_orders():
    if 'user_id' not in session:
        return redirect(url_for('login'))

    conn = get_db_connection()
    cur = conn.cursor(cursor_factory=RealDictCursor)

    cur.execute("""
        SELECT o.*, 
               (SELECT COUNT(*) FROM order_items WHERE order_id = o.orderid) as items_count
        FROM orders o
        WHERE o.user_id = %s
        ORDER BY o.created_at DESC
    """, (session['user_id'],))

    orders_list = cur.fetchall()

    cur.close()
    conn.close()

    return render_template('my_orders.html', orders=orders_list)


# Детали заказа
@app.route('/order/<int:order_id>')
def order_detail(order_id):
    if 'user_id' not in session:
        return redirect(url_for('login'))

    conn = get_db_connection()
    cur = conn.cursor(cursor_factory=RealDictCursor)

    # Получаем информацию о заказе
    cur.execute("""
        SELECT * FROM orders 
        WHERE orderid = %s AND user_id = %s
    """, (order_id, session['user_id']))

    order = cur.fetchone()

    if not order:
        flash('❌ Заказ не найден', 'error')
        return redirect(url_for('my_orders'))

    # Получаем товары в заказе
    cur.execute("""
        SELECT * FROM order_items 
        WHERE order_id = %s
    """, (order_id,))

    items = cur.fetchall()

    cur.close()
    conn.close()

    return render_template('order_detail.html', order=order, items=items)


# ========== ДОБАВЛЕНИЕ/РЕДАКТИРОВАНИЕ ТОВАРА ==========
@app.route('/product/edit/<product_id>', methods=['GET', 'POST'])
@app.route('/product/add', methods=['GET', 'POST'])
def edit_product(product_id=None):
    if 'user_role' not in session or session['user_role'] not in [3, 4]:
        flash('❌ Только администратор может редактировать товары', 'error')
        return redirect(url_for('products'))

    conn = get_db_connection()
    cur = conn.cursor(cursor_factory=RealDictCursor)

    if request.method == 'POST':
        articlenumber = request.form.get('articlenumber')
        name = request.form.get('name')
        description = request.form.get('description')
        category = request.form.get('category')
        manufacturer = request.form.get('manufacturer')
        cost = float(request.form.get('cost', 0))
        discount = int(request.form.get('discount', 0))
        quantity = int(request.form.get('quantity', 0))
        status = request.form.get('status', 'В наличии')

        # Обработка картинки
        image_file = request.files.get('product_image')
        image_path = None

        if image_file and image_file.filename and allowed_file(image_file.filename):
            filename = secure_filename(image_file.filename)
            ext = filename.rsplit('.', 1)[1].lower()
            timestamp = datetime.now().strftime('%Y%m%d_%H%M%S')

            file_id = articlenumber or product_id or f"new_{timestamp}"
            new_filename = f"{file_id}_{timestamp}.{ext}"
            filepath = os.path.join(app.config['UPLOAD_FOLDER'], new_filename)

            image_file.save(filepath)
            image_path = f"images/{new_filename}"

            if product_id:
                cur.execute("SELECT image_path FROM product WHERE productarticlenumber = %s", (product_id,))
                old_image = cur.fetchone()
                if old_image and old_image['image_path']:
                    old_filepath = os.path.join('static', old_image['image_path'])
                    if os.path.exists(old_filepath):
                        os.remove(old_filepath)

        if product_id:
            if image_path:
                cur.execute("""
                    UPDATE product 
                    SET productname = %s, productdescription = %s, productcategory = %s,
                        productmanufacturer = %s, productcost = %s, productdiscountamount = %s,
                        productquantityinstock = %s, productstatus = %s, image_path = %s
                    WHERE productarticlenumber = %s
                """, (
                name, description, category, manufacturer, cost, discount, quantity, status, image_path, product_id))
                flash('✅ Товар обновлен, картинка загружена', 'success')
            else:
                cur.execute("""
                    UPDATE product 
                    SET productname = %s, productdescription = %s, productcategory = %s,
                        productmanufacturer = %s, productcost = %s, productdiscountamount = %s,
                        productquantityinstock = %s, productstatus = %s
                    WHERE productarticlenumber = %s
                """, (name, description, category, manufacturer, cost, discount, quantity, status, product_id))
                flash('✅ Товар обновлен', 'success')
        else:
            if not articlenumber:
                flash('❌ Артикул товара обязателен', 'error')
                cur.close()
                conn.close()
                return redirect(url_for('edit_product'))

            cur.execute("""
                INSERT INTO product (
                    productarticlenumber, productname, productdescription, 
                    productcategory, productmanufacturer, productcost, productdiscountamount,
                    productquantityinstock, productstatus, image_path
                ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
            """, (
            articlenumber, name, description, category, manufacturer, cost, discount, quantity, status, image_path))
            flash('✅ Товар добавлен', 'success')

        cur.close()
        conn.close()
        return redirect(url_for('products'))

    product = None
    if product_id:
        cur.execute("SELECT * FROM product WHERE productarticlenumber = %s", (product_id,))
        product = cur.fetchone()

    cur.close()
    conn.close()

    return render_template('edit_product.html', product=product)


# ========== УДАЛЕНИЕ КАРТИНКИ ==========
@app.route('/product/delete_image/<product_id>')
def delete_product_image(product_id):
    if 'user_role' not in session or session['user_role'] not in [3, 4]:
        flash('❌ Только администратор может удалять картинки', 'error')
        return redirect(url_for('products'))

    conn = get_db_connection()
    cur = conn.cursor(cursor_factory=RealDictCursor)

    cur.execute("SELECT image_path FROM product WHERE productarticlenumber = %s", (product_id,))
    product = cur.fetchone()

    if product and product['image_path']:
        filepath = os.path.join('static', product['image_path'])
        if os.path.exists(filepath):
            os.remove(filepath)

        cur.execute("UPDATE product SET image_path = NULL WHERE productarticlenumber = %s", (product_id,))
        flash('✅ Картинка удалена', 'success')
    else:
        flash('❌ Картинка не найдена', 'error')

    cur.close()
    conn.close()
    return redirect(url_for('edit_product', product_id=product_id))


# ========== УДАЛЕНИЕ ТОВАРА ==========
@app.route('/product/delete/<product_id>')
def delete_product(product_id):
    if 'user_role' not in session or session['user_role'] not in [3, 4]:
        flash('❌ Только администратор может удалять товары', 'error')
        return redirect(url_for('products'))

    conn = get_db_connection()
    cur = conn.cursor()

    cur.execute("SELECT image_path FROM product WHERE productarticlenumber = %s", (product_id,))
    result = cur.fetchone()
    if result and result[0]:
        filepath = os.path.join('static', result[0])
        if os.path.exists(filepath):
            os.remove(filepath)

    cur.execute("DELETE FROM product WHERE productarticlenumber = %s", (product_id,))
    flash('✅ Товар удален', 'success')

    cur.close()
    conn.close()
    return redirect(url_for('products'))


# ========== ЗАКАЗЫ ==========
@app.route('/orders')
def orders():
    if 'user_role' not in session or session['user_role'] not in [2, 3, 4]:
        flash('❌ У вас нет доступа к заказам', 'error')
        return redirect(url_for('products'))

    conn = get_db_connection()
    cur = conn.cursor(cursor_factory=RealDictCursor)

    # Для менеджера и админа показываем все заказы
    cur.execute("SELECT * FROM orders ORDER BY orderdeliverydate DESC, orderid DESC")
    orders_list = cur.fetchall()

    cur.close()
    conn.close()

    return render_template('orders.html', orders=orders_list)


# ========== ДОБАВЛЕНИЕ/РЕДАКТИРОВАНИЕ ЗАКАЗА ==========
@app.route('/order/edit/<int:order_id>', methods=['GET', 'POST'])
@app.route('/order/add', methods=['GET', 'POST'])
def edit_order(order_id=None):
    if 'user_role' not in session or session['user_role'] not in [3, 4]:
        flash('❌ Только администратор может редактировать заказы', 'error')
        return redirect(url_for('orders'))

    conn = get_db_connection()
    cur = conn.cursor(cursor_factory=RealDictCursor)

    if request.method == 'POST':
        orderstatus = request.form.get('orderstatus')
        orderdeliverydate = request.form.get('orderdeliverydate')
        orderpickuppoint = request.form.get('orderpickuppoint')

        if orderdeliverydate:
            orderdeliverydate = f"{orderdeliverydate} 00:00:00"
        else:
            orderdeliverydate = None

        if order_id:
            cur.execute("""
                UPDATE orders 
                SET orderstatus = %s, orderdeliverydate = %s, orderpickuppoint = %s
                WHERE orderid = %s
            """, (orderstatus, orderdeliverydate, orderpickuppoint, order_id))
            flash('✅ Заказ обновлен', 'success')
        else:
            try:
                cur.execute("""
                    INSERT INTO orders (orderstatus, orderdeliverydate, orderpickuppoint)
                    VALUES (%s, %s, %s)
                """, (orderstatus, orderdeliverydate, orderpickuppoint))
                flash('✅ Заказ добавлен', 'success')
            except Exception as e:
                flash(f'❌ Ошибка: {str(e)}', 'error')

        cur.close()
        conn.close()
        return redirect(url_for('orders'))

    order = None
    if order_id:
        cur.execute("SELECT * FROM orders WHERE orderid = %s", (order_id,))
        order = cur.fetchone()

    statuses = ['Новый', 'В обработке', 'Собран', 'В пути', 'Готов к выдаче', 'Выдан', 'Отменен']

    cur.close()
    conn.close()

    return render_template('edit_order.html', order=order, statuses=statuses)


# ========== УДАЛЕНИЕ ЗАКАЗА ==========
@app.route('/order/delete/<int:order_id>')
def delete_order(order_id):
    if 'user_role' not in session or session['user_role'] not in [3, 4]:
        flash('❌ Только администратор может удалять заказы', 'error')
        return redirect(url_for('orders'))

    conn = get_db_connection()
    cur = conn.cursor()

    cur.execute("DELETE FROM orders WHERE orderid = %s", (order_id,))
    flash('✅ Заказ удален', 'success')

    cur.close()
    conn.close()
    return redirect(url_for('orders'))


# ========== ЗАПУСК ==========
if __name__ == '__main__':
    app.run(debug=True, port=5000)