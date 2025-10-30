from __future__ import annotations
from datetime import date, datetime
import calendar
import io

from flask import (
    Flask, render_template, request, redirect,
    url_for, flash, send_file
)
from flask_sqlalchemy import SQLAlchemy

# -------------------- App & DB --------------------
app = Flask(__name__)
app.config["SQLALCHEMY_DATABASE_URI"] = "sqlite:///learning_log.db"
app.config["SQLALCHEMY_TRACK_MODIFICATIONS"] = False
app.config["SECRET_KEY"] = "dev-key-change-me"  # 部署時請改掉

db = SQLAlchemy(app)


# -------------------- Models --------------------
class Student(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(64), unique=True, nullable=False)
    entries = db.relationship(
        "Entry", backref="student", lazy=True, cascade="all, delete-orphan"
    )


class Entry(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    the_date = db.Column(db.Date, nullable=False, index=True)
    content = db.Column(db.Text, nullable=False)
    created_at = db.Column(db.DateTime, default=datetime.utcnow, nullable=False)
    student_id = db.Column(db.Integer, db.ForeignKey("student.id"), nullable=False, index=True)


with app.app_context():
    db.create_all()
    # 建立示範學生，避免一開始是空的
    if Student.query.count() == 0:
        db.session.add_all([Student(name="Student A"), Student(name="Student B")])
        db.session.commit()


# -------------------- Helpers --------------------
WEEKDAY_ZH = ["一", "二", "三", "四", "五", "六", "日"]


def parse_date_or_today(date_str: str | None) -> date:
    if not date_str:
        return date.today()
    try:
        return datetime.strptime(date_str, "%Y-%m-%d").date()
    except ValueError:
        return date.today()


@app.context_processor
def inject_now():
    return {"now": datetime.utcnow}


# -------------------- Routes --------------------
@app.route("/")
def index():
    selected_date = parse_date_or_today(request.args.get("date"))

    # 學生列表 & 選取
    students = Student.query.order_by(Student.name.asc()).all()
    if not students:
        flash("尚未建立學生，請先新增學生。", "warning")
        return render_template(
            "index.html",
            entries=[],
            selected_date=selected_date,
            weekday_text=f"週{WEEKDAY_ZH[selected_date.weekday()]}",
            month_for_picker=selected_date.strftime("%Y-%m"),
            students=[],
            selected_student_id=None,
        )

    try:
        student_id = int(request.args.get("student_id") or students[0].id)
    except Exception:
        student_id = students[0].id

    # 月份選擇器（只影響 UI 顯示）
    month_qs = request.args.get("month")
    if month_qs:
        try:
            y, m = map(int, month_qs.split("-"))
            month_for_picker = f"{y:04d}-{m:02d}"
        except Exception:
            month_for_picker = selected_date.strftime("%Y-%m")
    else:
        month_for_picker = selected_date.strftime("%Y-%m")

    entries = (
        Entry.query.filter_by(the_date=selected_date, student_id=student_id)
        .order_by(Entry.created_at.asc())
        .all()
    )
    weekday_text = f"週{WEEKDAY_ZH[selected_date.weekday()]}"

    return render_template(
        "index.html",
        entries=entries,
        selected_date=selected_date,
        weekday_text=weekday_text,
        month_for_picker=month_for_picker,
        students=students,
        selected_student_id=student_id,
    )


@app.post("/add")
def add_entry():
    the_date_str = request.form.get("the_date")
    content = (request.form.get("content") or "").strip()
    the_date_val = parse_date_or_today(the_date_str)
    student_id = int(request.form.get("student_id"))

    if not content:
        flash("請輸入內容再新增。", "warning")
        return redirect(url_for("index", date=the_date_val.isoformat(), student_id=student_id))

    e = Entry(the_date=the_date_val, content=content, student_id=student_id)
    db.session.add(e)
    db.session.commit()
    flash("已新增一筆紀錄。", "success")
    return redirect(url_for("index", date=the_date_val.isoformat(), student_id=student_id))


@app.post("/delete/<int:entry_id>")
def delete_entry(entry_id: int):
    e = Entry.query.get_or_404(entry_id)
    d = e.the_date
    sid = e.student_id
    db.session.delete(e)
    db.session.commit()
    flash("已刪除一筆紀錄。", "info")
    return redirect(url_for("index", date=d.isoformat(), student_id=sid))


# ---- 編輯 ----
@app.route("/edit/<int:entry_id>", methods=["GET", "POST"])
def edit_entry(entry_id: int):
    e = Entry.query.get_or_404(entry_id)
    if request.method == "POST":
        new_content = (request.form.get("content") or "").strip()
        if not new_content:
            flash("內容不可為空。", "warning")
            return redirect(url_for("edit_entry", entry_id=entry_id))
        e.content = new_content
        db.session.commit()
        flash("已更新內容。", "success")
        return redirect(url_for("index", date=e.the_date.isoformat(), student_id=e.student_id))

    return render_template("edit.html", entry=e)


# ---- 新增學生 ----
@app.post("/students/add")
def add_student():
    name = (request.form.get("name") or "").strip()
    if not name:
        flash("學生名稱不可為空。", "warning")
        return redirect(url_for("index"))
    if Student.query.filter_by(name=name).first():
        flash("學生名稱已存在。", "warning")
        return redirect(url_for("index"))
    s = Student(name=name)
    db.session.add(s)
    db.session.commit()
    flash("已新增學生。", "success")
    return redirect(url_for("index", student_id=s.id))


# ---- 匯出 CSV（依月份+學生）----
@app.get("/export/csv")
def export_csv():
    month = request.args.get("month")  # YYYY-MM
    student_id = int(request.args.get("student_id"))
    if not month:
        flash("請提供月份（YYYY-MM）。", "warning")
        return redirect(url_for("index"))
    try:
        y, m = map(int, month.split("-"))
    except Exception:
        flash("月份格式錯誤。", "warning")
        return redirect(url_for("index"))

    first = date(y, m, 1)
    last_day = calendar.monthrange(y, m)[1]
    last = date(y, m, last_day)

    q = (
        Entry.query.filter(Entry.student_id == student_id)
        .filter(Entry.the_date >= first, Entry.the_date <= last)
        .order_by(Entry.the_date.asc(), Entry.created_at.asc())
    )

    import csv

    buf = io.StringIO()
    writer = csv.writer(buf)
    student = Student.query.get(student_id)
    writer.writerow(["Student", student.name if student else "Unknown"])
    writer.writerow(["Month", month])
    writer.writerow([])
    writer.writerow(["Date", "Content", "CreatedAt"])
    for e in q.all():
        writer.writerow([e.the_date.isoformat(), e.content, e.created_at.isoformat()])

    mem = io.BytesIO(buf.getvalue().encode("utf-8-sig"))  # Excel 友善
    filename = f"learning-log-{student.name if student else 'Unknown'}-{month}.csv"
    return send_file(mem, as_attachment=True, download_name=filename, mimetype="text/csv")


# ---- 匯出 PDF（簡易）----
@app.get("/export/pdf")
def export_pdf():
    try:
        from reportlab.lib.pagesizes import A4
        from reportlab.pdfgen import canvas
        from reportlab.lib.units import mm
    except Exception:
        flash("伺服器未安裝 reportlab，請先 pip install reportlab。", "warning")
        return redirect(url_for("index"))

    month = request.args.get("month")  # YYYY-MM
    student_id = int(request.args.get("student_id"))
    if not month:
        flash("請提供月份（YYYY-MM）。", "warning")
        return redirect(url_for("index"))
    try:
        y, m = map(int, month.split("-"))
    except Exception:
        flash("月份格式錯誤。", "warning")
        return redirect(url_for("index"))

    first = date(y, m, 1)
    last_day = calendar.monthrange(y, m)[1]
    last = date(y, m, last_day)

    q = (
        Entry.query.filter(Entry.student_id == student_id)
        .filter(Entry.the_date >= first, Entry.the_date <= last)
        .order_by(Entry.the_date.asc(), Entry.created_at.asc())
    )

    student = Student.query.get(student_id)

    mem = io.BytesIO()
    c = canvas.Canvas(mem, pagesize=A4)
    width, height = A4

    title = f"學習進度聯絡簿 - {student.name if student else 'Unknown'} - {month}"
    c.setFont("Helvetica-Bold", 14)
    c.drawString(20 * mm, height - 20 * mm, title)

    c.setFont("Helvetica", 11)
    y_pos = height - 30 * mm
    line_height = 6 * mm

    current_date = None
    for e in q.all():
        if y_pos < 20 * mm:
            c.showPage()
            c.setFont("Helvetica", 11)
            y_pos = height - 20 * mm
        if current_date != e.the_date:
            current_date = e.the_date
            c.setFont("Helvetica-Bold", 11)
            c.drawString(20 * mm, y_pos, e.the_date.isoformat())
            y_pos -= line_height
            c.setFont("Helvetica", 11)
        c.drawString(25 * mm, y_pos, f"• {e.content}")
        y_pos -= line_height

    c.showPage()
    c.save()

    mem.seek(0)
    filename = f"learning-log-{student.name if student else 'Unknown'}-{month}.pdf"
    return send_file(mem, as_attachment=True, download_name=filename, mimetype="application/pdf")


# -------------------- Main --------------------
if __name__ == "__main__":
    app.run(debug=True)
