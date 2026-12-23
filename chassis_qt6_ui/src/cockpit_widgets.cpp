#include "cockpit_widgets.h"

#include <QConicalGradient>
#include <QLinearGradient>
#include <QMouseEvent>
#include <QPainter>
#include <QPainterPath>
#include <QWheelEvent>
#include <QtMath>
#include <algorithm>

// ==================== SpeedGaugeWidget ====================
SpeedGaugeWidget::SpeedGaugeWidget(QWidget *parent) : QWidget(parent) {
    setMinimumSize(190, 190);
}

void SpeedGaugeWidget::setData(double speedMps, int motorRpm, double targetRpm, int maxRpm) {
    m_speedMps = speedMps;
    m_motorRpm = motorRpm;
    m_targetRpm = targetRpm;
    m_maxRpm = std::max(100, maxRpm);
    update();
}

void SpeedGaugeWidget::paintEvent(QPaintEvent *) {
    QPainter p(this);
    p.setRenderHint(QPainter::Antialiasing, true);

    const int side = std::min(width(), height());
    const QPointF center(width() / 2.0, height() / 2.0);
    const double radius = side * 0.43;
    const QRectF arcRect(center.x() - radius, center.y() - radius, radius * 2.0, radius * 2.0);

    // 外圈背景轨道（240 度，从 210° 到 -30°）
    QPen bgPen(QColor("#1E293B"), side * 0.065, Qt::SolidLine, Qt::RoundCap);
    p.setPen(bgPen);
    p.drawArc(arcRect, 210 * 16, -240 * 16);

    // 进度弧（按 RPM 比例）
    const double ratio = std::clamp(static_cast<double>(m_motorRpm) / m_maxRpm, 0.0, 1.0);
    QLinearGradient grad(arcRect.bottomLeft(), arcRect.topRight());
    grad.setColorAt(0.0, QColor("#06B6D4"));
    grad.setColorAt(0.65, QColor("#10B981"));
    grad.setColorAt(1.0, QColor("#F59E0B"));

    QPen valPen(QBrush(grad), side * 0.065, Qt::SolidLine, Qt::RoundCap);
    p.setPen(valPen);
    p.drawArc(arcRect, 210 * 16, static_cast<int>(-240.0 * ratio * 16.0));

    // 目标 RPM 刻度点
    if (m_targetRpm > 0.5) {
        const double tRatio = std::clamp(m_targetRpm / m_maxRpm, 0.0, 1.0);
        const double deg = 210.0 - 240.0 * tRatio;
        const double rad = qDegreesToRadians(deg);
        const QPointF pt(center.x() + radius * std::cos(rad), center.y() - radius * std::sin(rad));
        p.setPen(Qt::NoPen);
        p.setBrush(QColor("#FBBF24"));
        p.drawEllipse(pt, 5.0, 5.0);
    }

    // 中心速度读数
    p.setPen(QColor("#F8FAFC"));
    QFont speedFont("Sans Serif", std::max(16, side / 8), QFont::Bold);
    p.setFont(speedFont);
    p.drawText(QRectF(center.x() - radius, center.y() - 32, radius * 2, 36),
               Qt::AlignCenter, QString::number(m_speedMps, 'f', 2));

    p.setPen(QColor("#94A3B8"));
    QFont unitFont("Sans Serif", 9, QFont::Medium);
    p.setFont(unitFont);
    p.drawText(QRectF(center.x() - radius, center.y() + 4, radius * 2, 18),
               Qt::AlignCenter, QString("m/s  (%1 km/h)").arg(m_speedMps * 3.6, 0, 'f', 1));

    // 底部 RPM 数值
    p.setPen(QColor("#38BDF8"));
    QFont rpmFont("Sans Serif", 11, QFont::DemiBold);
    p.setFont(rpmFont);
    p.drawText(QRectF(center.x() - radius, center.y() + radius * 0.42, radius * 2, 22),
               Qt::AlignCenter, QString("%1 RPM").arg(m_motorRpm));

    p.setPen(QColor("#64748B"));
    p.setFont(QFont("Sans Serif", 8));
    p.drawText(QRectF(center.x() - radius, center.y() + radius * 0.68, radius * 2, 18),
               Qt::AlignCenter, QString("驱动速度/转速 (上限 %1)").arg(m_maxRpm));
}

// ==================== SteeringWheelWidget ====================
SteeringWheelWidget::SteeringWheelWidget(QWidget *parent) : QWidget(parent) {
    setMinimumSize(190, 190);
}

void SteeringWheelWidget::setData(double actualDeg, double targetDeg, double wheelDeg, bool enabled) {
    m_actualDeg = actualDeg;
    m_targetDeg = targetDeg;
    m_wheelDeg = wheelDeg;
    m_enabled = enabled;
    update();
}

void SteeringWheelWidget::paintEvent(QPaintEvent *) {
    QPainter p(this);
    p.setRenderHint(QPainter::Antialiasing, true);

    const int side = std::min(width(), height());
    const QPointF center(width() / 2.0, height() * 0.43);
    const double r = side * 0.32;

    // 外围参考环
    p.setPen(QPen(QColor("#1E293B"), 3));
    p.setBrush(Qt::NoBrush);
    p.drawEllipse(center, r + 10, r + 10);

    // 目标角度指示点（左正=逆时针，Qt 旋转顺时针为正故取负）
    if (m_enabled) {
        const double tRad = qDegreesToRadians(90.0 + m_targetDeg);
        const QPointF tPt(center.x() + (r + 10) * std::cos(tRad),
                          center.y() - (r + 10) * std::sin(tRad));
        p.setPen(Qt::NoPen);
        p.setBrush(QColor("#F59E0B"));
        p.drawEllipse(tPt, 5.0, 5.0);
    }

    // 旋转方向盘图形
    p.save();
    p.translate(center);
    p.rotate(-m_actualDeg); // 正数左转 -> 逆时针旋转

    // 外轮圈
    const QColor rimColor = m_enabled ? QColor("#38BDF8") : QColor("#64748B");
    p.setPen(QPen(rimColor, side * 0.055));
    p.setBrush(Qt::NoBrush);
    p.drawEllipse(QPointF(0, 0), r, r);

    // 顶部红色回正标识
    p.setPen(QPen(QColor("#EF4444"), side * 0.055, Qt::SolidLine, Qt::FlatCap));
    p.drawArc(QRectF(-r, -r, r * 2, r * 2), 82 * 16, 16 * 16);

    // 三辐条
    p.setPen(QPen(QColor("#334155"), side * 0.045, Qt::SolidLine, Qt::RoundCap));
    p.drawLine(QPointF(-r * 0.85, 0), QPointF(r * 0.85, 0));
    p.drawLine(QPointF(0, 0), QPointF(0, r * 0.85));

    // 中心盖
    p.setPen(QPen(rimColor, 2));
    p.setBrush(QColor("#0F172A"));
    p.drawEllipse(QPointF(0, 0), r * 0.28, r * 0.28);
    p.restore();

    // 底部文字信息
    p.setPen(QColor("#F8FAFC"));
    p.setFont(QFont("Sans Serif", 11, QFont::Bold));
    const QString dir = m_actualDeg > 0.5 ? "左" : (m_actualDeg < -0.5 ? "右" : "中");
    p.drawText(QRectF(0, height() - 48, width(), 22), Qt::AlignCenter,
               QString("方向盘 %1° (%2)").arg(m_actualDeg, 0, 'f', 0).arg(dir));

    p.setPen(QColor("#94A3B8"));
    p.setFont(QFont("Sans Serif", 9));
    p.drawText(QRectF(0, height() - 26, width(), 20), Qt::AlignCenter,
               QString("估算前轮 ≈ %1°").arg(m_wheelDeg, 0, 'f', 1));
}

// ==================== BrakeBarWidget ====================
BrakeBarWidget::BrakeBarWidget(QWidget *parent) : QWidget(parent) {
    setMinimumSize(130, 190);
}

void BrakeBarWidget::setData(int actualBar, double targetBar, int maxBar, bool brakeLight, bool enabled) {
    m_actualBar = actualBar;
    m_targetBar = targetBar;
    m_maxBar = std::max(10, maxBar);
    m_brakeLight = brakeLight;
    m_enabled = enabled;
    update();
}

void BrakeBarWidget::paintEvent(QPaintEvent *) {
    QPainter p(this);
    p.setRenderHint(QPainter::Antialiasing, true);

    const int barW = 34;
    const int barH = height() - 78;
    const int barX = (width() - barW) / 2;
    const int barY = 26;
    const QRectF track(barX, barY, barW, barH);

    // 顶部制动灯状态胶囊
    const QRectF pill(width() / 2.0 - 42, 4, 84, 18);
    p.setPen(Qt::NoPen);
    p.setBrush(m_brakeLight ? QColor("#EF4444") : QColor("#1E293B"));
    p.drawRoundedRect(pill, 9, 9);
    p.setPen(m_brakeLight ? QColor("#FFFFFF") : QColor("#64748B"));
    p.setFont(QFont("Sans Serif", 8, QFont::Bold));
    p.drawText(pill, Qt::AlignCenter, m_brakeLight ? "制动灯: 亮" : "制动灯: 灭");

    // 柱状轨道
    p.setPen(QPen(QColor("#334155"), 1.5));
    p.setBrush(QColor("#0F172A"));
    p.drawRoundedRect(track, 8, 8);

    // 实际压力填充
    const double ratio = std::clamp(static_cast<double>(m_actualBar) / m_maxBar, 0.0, 1.0);
    const double fillH = barH * ratio;
    if (fillH > 1.0) {
        QRectF fillRect(barX + 2, barY + barH - fillH + 2, barW - 4, std::max(2.0, fillH - 4));
        QLinearGradient grad(track.bottomLeft(), track.topLeft());
        grad.setColorAt(0.0, QColor("#F97316"));
        grad.setColorAt(1.0, QColor("#EF4444"));
        p.setPen(Qt::NoPen);
        p.setBrush(grad);
        p.drawRoundedRect(fillRect, 6, 6);
    }

    // 目标压力标线
    if (m_enabled && m_targetBar > 0.1) {
        const double tRatio = std::clamp(m_targetBar / m_maxBar, 0.0, 1.0);
        const double ty = barY + barH * (1.0 - tRatio);
        p.setPen(QPen(QColor("#FBBF24"), 2.5));
        p.drawLine(QPointF(barX - 8, ty), QPointF(barX + barW + 8, ty));
    }

    // 底部数值
    p.setPen(QColor("#F8FAFC"));
    p.setFont(QFont("Sans Serif", 12, QFont::Bold));
    p.drawText(QRectF(0, height() - 44, width(), 22), Qt::AlignCenter,
               QString("%1 bar").arg(m_actualBar));

    p.setPen(QColor("#64748B"));
    p.setFont(QFont("Sans Serif", 8));
    p.drawText(QRectF(0, height() - 22, width(), 18), Qt::AlignCenter,
               QString("制动压力 (限 %1)").arg(m_maxBar));
}

// ==================== WaveformWidget ====================
WaveformWidget::WaveformWidget(QWidget *parent) : QWidget(parent) {
    setMinimumHeight(140);
    setMouseTracking(true);
    setCursor(Qt::OpenHandCursor);
}

int WaveformWidget::maxScrollPos() const {
    if (m_samples.size() <= kWindowSamples) {
        return 0;
    }
    return static_cast<int>(m_samples.size() - kWindowSamples);
}

void WaveformWidget::emitViewState() {
    emit viewStateChanged(m_paused, m_scrollPos, maxScrollPos(), static_cast<int>(m_samples.size()));
}

void WaveformWidget::pushSample(double speedMps, double rpm, double steerDeg, double brakeBar) {
    m_samples.push_back({speedMps, rpm, steerDeg, brakeBar});
    bool droppedFront = false;
    while (m_samples.size() > kMaxHistory) {
        m_samples.pop_front();
        droppedFront = true;
    }

    const int maxPos = maxScrollPos();
    if (!m_paused) {
        m_scrollPos = maxPos;
    } else if (droppedFront && m_scrollPos > 0) {
        m_scrollPos = std::clamp(m_scrollPos - 1, 0, maxPos);
    } else {
        m_scrollPos = std::clamp(m_scrollPos, 0, maxPos);
    }

    emitViewState();
    update();
}

void WaveformWidget::clear() {
    m_samples.clear();
    m_scrollPos = 0;
    m_hoverX = -1;
    emitViewState();
    update();
}

void WaveformWidget::setPaused(bool paused) {
    if (m_paused == paused) {
        return;
    }
    m_paused = paused;
    if (!m_paused) {
        m_scrollPos = maxScrollPos();
    }
    emitViewState();
    update();
}

void WaveformWidget::setScrollPos(int pos) {
    const int maxPos = maxScrollPos();
    const int clamped = std::clamp(pos, 0, maxPos);
    if (clamped < maxPos && !m_paused) {
        m_paused = true;
    }
    if (clamped != m_scrollPos || m_paused) {
        m_scrollPos = clamped;
        emitViewState();
        update();
    }
}

void WaveformWidget::jumpToLatest() {
    m_paused = false;
    m_scrollPos = maxScrollPos();
    emitViewState();
    update();
}

void WaveformWidget::mousePressEvent(QMouseEvent *event) {
    if (event->button() == Qt::LeftButton && maxScrollPos() > 0) {
        m_dragging = true;
        m_dragStartX = static_cast<int>(event->position().x());
        m_dragStartScroll = m_scrollPos;
        if (!m_paused) {
            m_paused = true;
            emitViewState();
        }
        setCursor(Qt::ClosedHandCursor);
    }
    QWidget::mousePressEvent(event);
}

void WaveformWidget::mouseMoveEvent(QMouseEvent *event) {
    const int x = static_cast<int>(event->position().x());
    m_hoverX = x;
    if (m_dragging) {
        const double plotW = std::max(1.0, static_cast<double>(width() - 24));
        const int dx = x - m_dragStartX;
        const int deltaSamples = static_cast<int>(std::round(-dx * static_cast<double>(kWindowSamples) / plotW));
        setScrollPos(m_dragStartScroll + deltaSamples);
    } else {
        update();
    }
    QWidget::mouseMoveEvent(event);
}

void WaveformWidget::mouseReleaseEvent(QMouseEvent *event) {
    if (event->button() == Qt::LeftButton && m_dragging) {
        m_dragging = false;
        setCursor(Qt::OpenHandCursor);
    }
    QWidget::mouseReleaseEvent(event);
}

void WaveformWidget::leaveEvent(QEvent *event) {
    m_hoverX = -1;
    update();
    QWidget::leaveEvent(event);
}

void WaveformWidget::wheelEvent(QWheelEvent *event) {
    if (maxScrollPos() <= 0) {
        QWidget::wheelEvent(event);
        return;
    }
    const int delta = event->angleDelta().y() != 0 ? event->angleDelta().y() : event->angleDelta().x();
    const int step = (delta > 0) ? -20 : 20;  // 向上/左滚查看更早历史，向下/右滚靠近最新
    setScrollPos(m_scrollPos + step);
    event->accept();
}

void WaveformWidget::paintEvent(QPaintEvent *) {
    QPainter p(this);
    p.setRenderHint(QPainter::Antialiasing, true);

    const QRectF bg(0, 0, width(), height());
    p.setPen(QPen(QColor("#1E293B"), 1));
    p.setBrush(QColor("#0B1120"));
    p.drawRoundedRect(bg.adjusted(0.5, 0.5, -0.5, -0.5), 8, 8);

    const QRectF plot(12, 26, width() - 24, height() - 44);

    // 网格线
    p.setPen(QPen(QColor("#1E293B"), 1, Qt::DashLine));
    for (int i = 0; i <= 4; ++i) {
        const double y = plot.top() + plot.height() * i / 4.0;
        p.drawLine(QPointF(plot.left(), y), QPointF(plot.right(), y));
    }

    // 图例
    p.setFont(QFont("Sans Serif", 8, QFont::Bold));
    struct Legend { QString label; QColor color; };
    const Legend legends[] = {
        {"车速(0~2m/s)", QColor("#38BDF8")},
        {"转速(0~1000rpm)", QColor("#10B981")},
        {"转角(-200~+200°)", QColor("#F59E0B")},
        {"制动(0~35bar)", QColor("#EF4444")},
    };
    double lx = 14.0;
    for (const auto &lg : legends) {
        p.setPen(Qt::NoPen);
        p.setBrush(lg.color);
        p.drawEllipse(QPointF(lx + 4, 13), 4, 4);
        p.setPen(QColor("#CBD5E1"));
        p.drawText(QRectF(lx + 12, 4, 118, 18), Qt::AlignVCenter | Qt::AlignLeft, lg.label);
        lx += 122.0;
    }

    // 右上角暂停/回看徽章
    if (m_paused) {
        const QRectF badge(width() - 92, 4, 82, 17);
        p.setPen(Qt::NoPen);
        p.setBrush(QColor("#B45309"));
        p.drawRoundedRect(badge, 4, 4);
        p.setPen(QColor("#FEF3C7"));
        p.setFont(QFont("Sans Serif", 8, QFont::Bold));
        p.drawText(badge, Qt::AlignCenter, "⏸ 已暂停回看");
    }

    if (m_samples.size() < 2) {
        p.setPen(QColor("#475569"));
        p.drawText(plot, Qt::AlignCenter, "等待实时遥测波形数据...");
        return;
    }

    const size_t startIdx = static_cast<size_t>(std::clamp(m_scrollPos, 0, maxScrollPos()));
    const size_t count = std::min(kWindowSamples, m_samples.size() - startIdx);
    const double denom = static_cast<double>(kWindowSamples - 1);

    auto drawSeries = [&](auto getter, double minVal, double maxVal, const QColor &color) {
        QPainterPath path;
        for (size_t i = 0; i < count; ++i) {
            const double x = plot.left() + plot.width() * static_cast<double>(i) / denom;
            const double norm = std::clamp((getter(m_samples[startIdx + i]) - minVal) / (maxVal - minVal), 0.0, 1.0);
            const double y = plot.bottom() - norm * plot.height();
            if (i == 0) path.moveTo(x, y);
            else path.lineTo(x, y);
        }
        p.setPen(QPen(color, 1.8));
        p.setBrush(Qt::NoBrush);
        p.drawPath(path);
    };

    drawSeries([](const Sample &s) { return s.speedMps; }, 0.0, 2.0, QColor("#38BDF8"));
    drawSeries([](const Sample &s) { return s.rpm; }, 0.0, 1000.0, QColor("#10B981"));
    drawSeries([](const Sample &s) { return s.steerDeg; }, -200.0, 200.0, QColor("#F59E0B"));
    drawSeries([](const Sample &s) { return s.brakeBar; }, 0.0, 35.0, QColor("#EF4444"));

    // 底部时间范围标尺（按 20Hz = 0.05s/样本）
    const int latestIdx = static_cast<int>(m_samples.size()) - 1;
    const double leftAgoS = (latestIdx - static_cast<int>(startIdx)) * 0.05;
    const double rightAgoS = (latestIdx - static_cast<int>(startIdx + count - 1)) * 0.05;
    p.setPen(QColor("#64748B"));
    p.setFont(QFont("Sans Serif", 8));
    p.drawText(QRectF(plot.left(), plot.bottom() + 2, 120, 14), Qt::AlignLeft | Qt::AlignVCenter,
               QString("-%1 s").arg(leftAgoS, 0, 'f', 1));
    p.drawText(QRectF(plot.right() - 120, plot.bottom() + 2, 120, 14), Qt::AlignRight | Qt::AlignVCenter,
               rightAgoS < 0.1 ? "最新 (0.0 s)" : QString("-%1 s").arg(rightAgoS, 0, 'f', 1));

    // 鼠标悬停十字线与历史读数提示框
    if (m_hoverX >= plot.left() && m_hoverX <= plot.right() && count >= 2) {
        const double frac = (m_hoverX - plot.left()) / std::max(1.0, plot.width());
        const size_t localIdx = std::min(count - 1, static_cast<size_t>(std::round(frac * denom)));
        const double snapX = plot.left() + plot.width() * static_cast<double>(localIdx) / denom;
        const Sample &s = m_samples[startIdx + localIdx];
        const double agoS = (latestIdx - static_cast<int>(startIdx + localIdx)) * 0.05;

        p.setPen(QPen(QColor("#94A3B8"), 1, Qt::DotLine));
        p.drawLine(QPointF(snapX, plot.top()), QPointF(snapX, plot.bottom()));

        const QString tip = QString("-%1s | 速:%2m/s | 转:%3rpm | 角:%4° | 制:%5bar")
                                .arg(agoS, 0, 'f', 1)
                                .arg(s.speedMps, 0, 'f', 2)
                                .arg(s.rpm, 0, 'f', 0)
                                .arg(s.steerDeg, 0, 'f', 0)
                                .arg(s.brakeBar, 0, 'f', 0);
        p.setFont(QFont("Sans Serif", 8, QFont::Medium));
        const int tipW = p.fontMetrics().horizontalAdvance(tip) + 14;
        const double tipX = std::clamp(snapX - tipW / 2.0, plot.left(), plot.right() - tipW);
        const QRectF tipRect(tipX, plot.top() + 2, tipW, 18);
        p.setPen(QPen(QColor("#334155"), 1));
        p.setBrush(QColor(15, 23, 42, 225));
        p.drawRoundedRect(tipRect, 4, 4);
        p.setPen(QColor("#F8FAFC"));
        p.drawText(tipRect, Qt::AlignCenter, tip);
    }
}
