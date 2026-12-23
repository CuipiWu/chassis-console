#include "main_window.h"

#include <QApplication>
#include <QCloseEvent>
#include <QDateTime>
#include <QFrame>
#include <QGridLayout>
#include <QGroupBox>
#include <QHBoxLayout>
#include <QKeyEvent>
#include <QShortcut>
#include <QSignalBlocker>
#include <QStatusBar>
#include <QTabWidget>
#include <QVBoxLayout>
#include <algorithm>
#include <cmath>

MainWindow::MainWindow(QWidget *parent)
    : QMainWindow(parent),
      m_client(new ChassisClient(this)),
      m_kbTimer(new QTimer(this)) {
    setWindowTitle("实训小车线控底盘座舱控制系统 (Qt6 / WASD+方向键操控)");
    resize(1280, 880);

    buildUi();

    // 防止按钮和滑块抢占方向键/空格键焦点（鼠标点击拖拽完全不受影响）
    for (auto *btn : findChildren<QPushButton *>()) {
        btn->setFocusPolicy(Qt::NoFocus);
    }
    for (auto *sld : findChildren<QSlider *>()) {
        sld->setFocusPolicy(Qt::NoFocus);
    }
    for (auto *chk : findChildren<QCheckBox *>()) {
        chk->setFocusPolicy(Qt::NoFocus);
    }
    if (m_canLog) {
        m_canLog->setFocusPolicy(Qt::ClickFocus);
    }

    qApp->installEventFilter(this);

    connect(m_client, &ChassisClient::telemetryUpdated, this, &MainWindow::onTelemetryUpdated);
    connect(m_client, &ChassisClient::connectionChanged, this, &MainWindow::onConnectionChanged);
    connect(m_client, &ChassisClient::commandReply, this, &MainWindow::onCommandReply);

    if (!m_client->startListening(8766)) {
        m_lblReply->setText("⚠️ 无法绑定遥测端口 8766（可能已有 UI 实例运行）");
    }

    // 20 Hz (50ms) 键盘连续控制循环
    m_kbTimer->setInterval(50);
    connect(m_kbTimer, &QTimer::timeout, this, &MainWindow::onKeyboardTick);
    m_kbTimer->start();
}

MainWindow::~MainWindow() = default;

void MainWindow::closeEvent(QCloseEvent *event) {
    m_kbTimer->stop();
    m_client->stopRecording();
    m_client->sendReleaseAll();
    event->accept();
}

void MainWindow::clearKeyboardState() {
    if (m_pressedKeys.isEmpty() && !m_kbDriving && !m_kbBraking) {
        return;
    }
    m_pressedKeys.clear();
    if (m_kbDriving && m_chkHoldDrive && m_chkHoldDrive->isChecked()) {
        m_kbDriving = false;
        m_client->sendDriveRpm(0, false);
    }
    if (m_kbBraking) {
        m_kbBraking = false;
        m_client->sendBrakeDisable();
    }
    updateKeyBadges();
}

void MainWindow::applyGearSwitchPriority(int gear) {
    // 换档最高优先级：立即中断当前键盘/鼠标驱动动作，防止按住 W 时换档后继续误驱动
    m_kbDriving = false;
    m_curDriveActive = false;
    m_pressedKeys.remove(Qt::Key_W);
    m_pressedKeys.remove(Qt::Key_Up);
    if (gear == 3) {
        // P 档锁止驱动与转向：同时清除转向按键保持状态
        m_pressedKeys.remove(Qt::Key_A);
        m_pressedKeys.remove(Qt::Key_Left);
        m_pressedKeys.remove(Qt::Key_D);
        m_pressedKeys.remove(Qt::Key_Right);
    }
    m_currentGear = gear;
    m_client->sendDriveGear(gear);
    updateKeyBadges();
}

bool MainWindow::eventFilter(QObject *watched, QEvent *event) {
    if (event->type() == QEvent::WindowDeactivate) {
        if (watched == this) {
            clearKeyboardState();
        }
        return QMainWindow::eventFilter(watched, event);
    }

    if (event->type() != QEvent::KeyPress && event->type() != QEvent::KeyRelease) {
        return QMainWindow::eventFilter(watched, event);
    }

    auto *ke = static_cast<QKeyEvent *>(event);
    const int key = ke->key();
    const bool isPress = (event->type() == QEvent::KeyPress);

    // 空格键：全局最高优先级一键急停
    if (key == Qt::Key_Space) {
        if (isPress && !ke->isAutoRepeat()) {
            m_pressedKeys.clear();
            m_kbDriving = false;
            m_kbBraking = false;
            m_currentGear = 0;
            m_client->sendEStop(20);
            updateKeyBadges();
        }
        return true;
    }

    const bool isControlKey = (
        key == Qt::Key_W || key == Qt::Key_Up ||
        key == Qt::Key_S || key == Qt::Key_Down ||
        key == Qt::Key_A || key == Qt::Key_Left ||
        key == Qt::Key_D || key == Qt::Key_Right ||
        key == Qt::Key_N || key == Qt::Key_P ||
        key == Qt::Key_R || key == Qt::Key_F
    );

    if (!isControlKey) {
        return QMainWindow::eventFilter(watched, event);
    }

    // 忽略长按自动连发事件，仅跟踪真实物理按下与抬起
    if (ke->isAutoRepeat()) {
        return true;
    }

    if (isPress) {
        // 1. 换档优先级高于 D/R 行驶控制：无论当前是否按住 WASD，换档键立即中断驱动并切换档位
        if (key == Qt::Key_N) {
            m_pressedKeys.insert(key);
            m_lastFlashGearKey = Qt::Key_N;
            applyGearSwitchPriority(0);
            return true;
        }
        if (key == Qt::Key_P) {
            m_pressedKeys.insert(key);
            m_lastFlashGearKey = Qt::Key_P;
            applyGearSwitchPriority(3);
            return true;
        }
        if (key == Qt::Key_R) {
            m_pressedKeys.insert(key);
            m_lastFlashGearKey = Qt::Key_R;
            applyGearSwitchPriority(2);
            return true;
        }
        if (key == Qt::Key_F) {
            m_pressedKeys.insert(key);
            m_lastFlashGearKey = Qt::Key_F;
            applyGearSwitchPriority(1);
            return true;
        }

        // 2. P 档锁止检查：禁止控制驱动与转向
        if (m_currentGear == 3 && (
                key == Qt::Key_W || key == Qt::Key_Up ||
                key == Qt::Key_A || key == Qt::Key_Left ||
                key == Qt::Key_D || key == Qt::Key_Right)) {
            m_lblReply->setText("🔒 [P档锁止] 当前为 P 驻车档，不可控制驱动和转向");
            return true;
        }

        // 3. N 档禁驱检查：禁止 WASD 控制驱动（仅允许转向与制动减速）
        if (m_currentGear == 0 && (key == Qt::Key_W || key == Qt::Key_Up)) {
            m_lblReply->setText("⚠️ [N档禁驱] 当前为 N 空档，不可控制驱动（请先挂 D 或 R 档）");
            return true;
        }

        m_pressedKeys.insert(key);

        if (key == Qt::Key_W || key == Qt::Key_Up) {
            // 仅在 D(1) 或 R(2) 档允许驱动，绝不越权自动改档位
            m_kbBraking = false;
            m_kbDriving = true;
            m_client->sendDriveRpm(m_driveSpin->value(), false);
        } else if (key == Qt::Key_S || key == Qt::Key_Down) {
            m_kbDriving = false;
            m_kbBraking = true;
            const int decelBar = m_brakeSpin->value() > 0 ? m_brakeSpin->value() : 10;
            m_client->sendBrakePressure(decelBar);
        }
    } else {
        m_pressedKeys.remove(key);
        if (key == m_lastFlashGearKey) {
            m_lastFlashGearKey = 0;
        }

        const bool stillForward = m_pressedKeys.contains(Qt::Key_W) || m_pressedKeys.contains(Qt::Key_Up);
        const bool stillDecel = m_pressedKeys.contains(Qt::Key_S) || m_pressedKeys.contains(Qt::Key_Down);

        if ((key == Qt::Key_W || key == Qt::Key_Up) && !stillForward) {
            if (m_chkHoldDrive->isChecked() && m_kbDriving) {
                m_kbDriving = false;
                m_client->sendDriveRpm(0, false);
            }
        }
        if ((key == Qt::Key_S || key == Qt::Key_Down) && !stillDecel) {
            if (m_kbBraking) {
                m_kbBraking = false;
                m_client->sendBrakeDisable();
            }
        }
    }

    updateKeyBadges();
    return true;
}

void MainWindow::onKeyboardTick() {
    constexpr double kDt = 0.05; // 50 ms
    const bool goForward = m_pressedKeys.contains(Qt::Key_W) || m_pressedKeys.contains(Qt::Key_Up);
    const bool goDecel = m_pressedKeys.contains(Qt::Key_S) || m_pressedKeys.contains(Qt::Key_Down);
    const bool turnLeft = m_pressedKeys.contains(Qt::Key_A) || m_pressedKeys.contains(Qt::Key_Left);
    const bool turnRight = m_pressedKeys.contains(Qt::Key_D) || m_pressedKeys.contains(Qt::Key_Right);

    // 仅在 D(1) 或 R(2) 档允许持续下发驱动，N(0) 与 P(3) 严禁驱动
    if (goForward && !goDecel && (m_currentGear == 1 || m_currentGear == 2)) {
        m_kbDriving = true;
        m_client->sendDriveRpm(m_driveSpin->value(), false);
    }

    // P(3) 档完全锁止转向，不下发任何转向指令
    if (m_currentGear == 3) {
        return;
    }

    // 左右转向：严格按 UI 转向控制台设定的角速度 (°/s) 平滑推进转角
    const double rateDegS = static_cast<double>(m_steerRateSpin->value());
    const double maxDeg = static_cast<double>(m_steerSlider->maximum());
    const double stepDeg = rateDegS * kDt;

    if (turnLeft && !turnRight) {
        m_kbSteerDeg = std::clamp(m_kbSteerDeg + stepDeg, -maxDeg, maxDeg);
        const int rounded = static_cast<int>(std::round(m_kbSteerDeg));
        {
            QSignalBlocker b1(m_steerSlider), b2(m_steerSpin);
            m_steerSlider->setValue(rounded);
            m_steerSpin->setValue(rounded);
        }
        m_client->sendSteerAngle(rounded);
    } else if (turnRight && !turnLeft) {
        m_kbSteerDeg = std::clamp(m_kbSteerDeg - stepDeg, -maxDeg, maxDeg);
        const int rounded = static_cast<int>(std::round(m_kbSteerDeg));
        {
            QSignalBlocker b1(m_steerSlider), b2(m_steerSpin);
            m_steerSlider->setValue(rounded);
            m_steerSpin->setValue(rounded);
        }
        m_client->sendSteerAngle(rounded);
    } else if (m_chkAutoCenter->isChecked() && std::abs(m_kbSteerDeg) > 0.5) {
        if (m_kbSteerDeg > 0.0) {
            m_kbSteerDeg = std::max(0.0, m_kbSteerDeg - stepDeg);
        } else {
            m_kbSteerDeg = std::min(0.0, m_kbSteerDeg + stepDeg);
        }
        const int rounded = static_cast<int>(std::round(m_kbSteerDeg));
        {
            QSignalBlocker b1(m_steerSlider), b2(m_steerSpin);
            m_steerSlider->setValue(rounded);
            m_steerSpin->setValue(rounded);
        }
        m_client->sendSteerAngle(rounded);
    }
}

void MainWindow::updateKeyBadges() {
    auto styleKey = [](QLabel *lbl, bool active, const char *activeBg = "#0284C7") {
        if (!lbl) return;
        lbl->setStyleSheet(
            active
                ? QString("background: %1; color: #FFFFFF; padding: 3px 8px; border-radius: 4px; font-weight: bold;")
                      .arg(activeBg)
                : "background: #1E293B; color: #94A3B8; padding: 3px 8px; border-radius: 4px; font-weight: bold;");
    };

    const bool wOn = m_pressedKeys.contains(Qt::Key_W) || m_pressedKeys.contains(Qt::Key_Up);
    const bool sOn = m_pressedKeys.contains(Qt::Key_S) || m_pressedKeys.contains(Qt::Key_Down);
    const bool aOn = m_pressedKeys.contains(Qt::Key_A) || m_pressedKeys.contains(Qt::Key_Left);
    const bool dOn = m_pressedKeys.contains(Qt::Key_D) || m_pressedKeys.contains(Qt::Key_Right);

    styleKey(m_keyBadgeW, wOn, "#059669");
    styleKey(m_keyBadgeS, sOn, "#DC2626");
    styleKey(m_keyBadgeA, aOn, "#0284C7");
    styleKey(m_keyBadgeD, dOn, "#0284C7");
    styleKey(m_keyBadgeN, m_pressedKeys.contains(Qt::Key_N), "#D97706");
    styleKey(m_keyBadgeP, m_pressedKeys.contains(Qt::Key_P), "#D97706");
    styleKey(m_keyBadgeR, m_pressedKeys.contains(Qt::Key_R), "#7C3AED");
}

void MainWindow::buildUi() {
    auto *central = new QWidget(this);
    auto *root = new QVBoxLayout(central);
    root->setContentsMargins(10, 8, 10, 8);
    root->setSpacing(7);

    // 1. 顶部整车状态栏 + 急停
    root->addWidget(buildTopBar());

    // 2. 键盘操控状态指示栏
    root->addWidget(buildKeyboardBar());

    // 3. 中部：左侧座舱仪表 + 右侧实时波形
    auto *dashLayout = new QHBoxLayout();
    dashLayout->setSpacing(8);

    auto *clusterBox = new QFrame();
    clusterBox->setObjectName("card");
    auto *clusterLay = new QHBoxLayout(clusterBox);
    clusterLay->setContentsMargins(8, 6, 8, 6);
    m_steerWheel = new SteeringWheelWidget();
    m_speedGauge = new SpeedGaugeWidget();
    m_brakeBar = new BrakeBarWidget();
    clusterLay->addWidget(m_steerWheel, 1);
    clusterLay->addWidget(m_speedGauge, 1);
    clusterLay->addWidget(m_brakeBar, 0);

    auto *waveBox = new QFrame();
    waveBox->setObjectName("card");
    auto *waveLay = new QVBoxLayout(waveBox);
    waveLay->setContentsMargins(6, 6, 6, 6);
    waveLay->setSpacing(4);

    auto *waveTool = new QHBoxLayout();
    waveTool->setSpacing(6);
    m_btnWavePause = new QPushButton("⏸ 暂停波形");
    m_btnWavePause->setCheckable(true);
    auto *btnWaveLatest = new QPushButton("⏭ 回到实时");
    auto *btnWaveClear = new QPushButton("清空");
    m_lblWaveInfo = new QLabel("缓存: 0.0 s (支持拖拽/滚轮/滚动条左右回看)");
    m_lblWaveInfo->setStyleSheet("color: #94A3B8; font-size: 11px;");
    waveTool->addWidget(m_btnWavePause);
    waveTool->addWidget(btnWaveLatest);
    waveTool->addWidget(btnWaveClear);
    waveTool->addStretch();
    waveTool->addWidget(m_lblWaveInfo);
    waveLay->addLayout(waveTool);

    m_waveform = new WaveformWidget();
    waveLay->addWidget(m_waveform, 1);

    m_waveScroll = new QScrollBar(Qt::Horizontal);
    m_waveScroll->setRange(0, 0);
    m_waveScroll->setPageStep(240);
    m_waveScroll->setSingleStep(20);
    waveLay->addWidget(m_waveScroll);

    connect(m_btnWavePause, &QPushButton::toggled, this, [this](bool checked) {
        m_waveform->setPaused(checked);
    });
    connect(btnWaveLatest, &QPushButton::clicked, this, [this]() {
        m_waveform->jumpToLatest();
    });
    connect(btnWaveClear, &QPushButton::clicked, this, [this]() {
        m_waveform->clear();
    });
    connect(m_waveScroll, &QScrollBar::valueChanged, this, [this](int val) {
        m_waveform->setScrollPos(val);
    });
    connect(m_waveform, &WaveformWidget::viewStateChanged, this,
            [this](bool paused, int scrollPos, int maxScroll, int totalSamples) {
                {
                    QSignalBlocker b1(m_btnWavePause);
                    m_btnWavePause->setChecked(paused);
                    m_btnWavePause->setText(paused ? "▶ 继续实时" : "⏸ 暂停波形");
                    m_btnWavePause->setStyleSheet(
                        paused ? "background: #B45309; color: #FEF3C7; font-weight: bold;" : "");
                }
                {
                    QSignalBlocker b2(m_waveScroll);
                    m_waveScroll->setRange(0, maxScroll);
                    m_waveScroll->setValue(scrollPos);
                }
                const double totalS = totalSamples * 0.05;
                m_lblWaveInfo->setText(
                    QString("缓存: %1 s | %2").arg(totalS, 0, 'f', 1).arg(paused ? "历史回看(后台持续记录)" : "实时滚动"));
            });

    dashLayout->addWidget(clusterBox, 5);
    dashLayout->addWidget(waveBox, 4);
    root->addLayout(dashLayout, 2);

    // 4. 三大控制面板（转向 / 驱动 / 制动）
    auto *ctrlLayout = new QHBoxLayout();
    ctrlLayout->setSpacing(8);
    ctrlLayout->addWidget(buildSteerCard(), 1);
    ctrlLayout->addWidget(buildDriveCard(), 1);
    ctrlLayout->addWidget(buildBrakeCard(), 1);
    root->addLayout(ctrlLayout, 2);

    // 5. 灯光与喇叭控制条
    root->addWidget(buildLightBar());

    // 6. 底部 Tab：原始 CAN 报文日志 + 安全限幅参数
    root->addWidget(buildBottomTabs(), 2);

    setCentralWidget(central);

    m_lblReply = new QLabel(
        "就绪：WASD / 方向键操控移动（转速与角速度由下方控制台设定）| N=空档 P=驻车 R=倒车 | [空格键]=一键急停");
    statusBar()->addWidget(m_lblReply, 1);
}

QWidget *MainWindow::buildTopBar() {
    auto *bar = new QFrame();
    bar->setObjectName("topBar");
    auto *lay = new QHBoxLayout(bar);
    lay->setContentsMargins(12, 6, 12, 6);
    lay->setSpacing(12);

    m_lblConn = new QLabel("● 离线");
    m_lblConn->setStyleSheet("color: #EF4444; font-weight: bold; font-size: 13px;");
    lay->addWidget(m_lblConn);

    m_lblMode = new QLabel("模式: --");
    m_lblMode->setObjectName("badge");
    lay->addWidget(m_lblMode);

    m_lblGear = new QLabel("档位: N档");
    m_lblGear->setObjectName("badge");
    lay->addWidget(m_lblGear);

    m_lblFault = new QLabel("故障: 无故障");
    m_lblFault->setObjectName("badgeOk");
    lay->addWidget(m_lblFault);

    m_lblBatt = new QLabel("电池: --V");
    m_lblBatt->setStyleSheet("color: #E2E8F0; font-weight: bold;");
    lay->addWidget(m_lblBatt);

    m_socBar = new QProgressBar();
    m_socBar->setRange(0, 100);
    m_socBar->setValue(0);
    m_socBar->setFixedWidth(90);
    m_socBar->setFormat("%p%");
    lay->addWidget(m_socBar);

    m_lblHz = new QLabel("CAN: 0Hz");
    m_lblHz->setStyleSheet("color: #94A3B8; font-size: 11px;");
    lay->addWidget(m_lblHz);

    lay->addStretch();

    m_btnRecord = new QPushButton("● 录制 CSV");
    m_btnRecord->setObjectName("btnSecondary");
    connect(m_btnRecord, &QPushButton::clicked, this, &MainWindow::onToggleRecord);
    lay->addWidget(m_btnRecord);

    auto *btnRelease = new QPushButton("全释放(N档)");
    btnRelease->setObjectName("btnSecondary");
    connect(btnRelease, &QPushButton::clicked, this, [this]() {
        m_kbDriving = false;
        m_kbBraking = false;
        m_kbSteerDeg = 0.0;
        m_client->sendReleaseAll();
    });
    lay->addWidget(btnRelease);

    auto *btnEStop = new QPushButton("⛔ 一键急停 [Space]");
    btnEStop->setObjectName("btnEStop");
    btnEStop->setMinimumHeight(34);
    connect(btnEStop, &QPushButton::clicked, this, [this]() {
        m_pressedKeys.clear();
        m_kbDriving = false;
        m_kbBraking = false;
        m_client->sendEStop(20);
        updateKeyBadges();
    });
    lay->addWidget(btnEStop);

    return bar;
}

QWidget *MainWindow::buildKeyboardBar() {
    auto *bar = new QFrame();
    bar->setObjectName("card");
    auto *lay = new QHBoxLayout(bar);
    lay->setContentsMargins(12, 5, 12, 5);
    lay->setSpacing(6);

    auto *title = new QLabel("⌨ 键盘驾驶:");
    title->setStyleSheet("color: #38BDF8; font-weight: bold;");
    lay->addWidget(title);

    m_keyBadgeW = new QLabel("W / ↑ 前进");
    m_keyBadgeS = new QLabel("S / ↓ 减速");
    m_keyBadgeA = new QLabel("A / ← 左转");
    m_keyBadgeD = new QLabel("D / → 右转");
    m_keyBadgeN = new QLabel("N 空档");
    m_keyBadgeP = new QLabel("P 驻车");
    m_keyBadgeR = new QLabel("R 倒车");

    lay->addWidget(m_keyBadgeW);
    lay->addWidget(m_keyBadgeS);
    lay->addWidget(m_keyBadgeA);
    lay->addWidget(m_keyBadgeD);
    lay->addSpacing(8);
    lay->addWidget(m_keyBadgeN);
    lay->addWidget(m_keyBadgeP);
    lay->addWidget(m_keyBadgeR);

    lay->addStretch();

    m_chkHoldDrive = new QCheckBox("松开 W/↑ 自动收油");
    m_chkHoldDrive->setChecked(true);
    m_chkAutoCenter = new QCheckBox("松开 A/D 自动回正");
    m_chkAutoCenter->setChecked(true);
    lay->addWidget(m_chkHoldDrive);
    lay->addWidget(m_chkAutoCenter);

    updateKeyBadges();
    return bar;
}

QWidget *MainWindow::buildSteerCard() {
    auto *box = new QGroupBox("转向控制台 (0x11A | A/← 左转, D/→ 右转)");
    auto *lay = new QVBoxLayout(box);
    lay->setSpacing(6);

    m_lblSteerStatus = new QLabel("状态: 禁用 | 目标: 0° | 斜坡输出: 0°");
    m_lblSteerStatus->setStyleSheet("color: #94A3B8; font-size: 11px;");
    lay->addWidget(m_lblSteerStatus);

    // 转角行
    auto *angRow = new QHBoxLayout();
    angRow->addWidget(new QLabel("方向盘转角:"));
    m_steerSlider = new QSlider(Qt::Horizontal);
    m_steerSlider->setRange(-200, 200);
    m_steerSlider->setValue(0);
    m_steerSpin = new QSpinBox();
    m_steerSpin->setRange(-200, 200);
    m_steerSpin->setSuffix("°");
    angRow->addWidget(m_steerSlider, 1);
    angRow->addWidget(m_steerSpin);
    lay->addLayout(angRow);

    connect(m_steerSlider, &QSlider::valueChanged, this, [this](int v) {
        {
            QSignalBlocker b(m_steerSpin);
            m_steerSpin->setValue(v);
        }
        m_kbSteerDeg = static_cast<double>(v);
        m_client->sendSteerAngle(v);
    });
    connect(m_steerSpin, QOverload<int>::of(&QSpinBox::valueChanged), this, [this](int v) {
        {
            QSignalBlocker b(m_steerSlider);
            m_steerSlider->setValue(v);
        }
        m_kbSteerDeg = static_cast<double>(v);
        m_client->sendSteerAngle(v);
    });

    // 角速度行（由 UI 控制台直接决定键盘与鼠标转向角速度）
    auto *rateRow = new QHBoxLayout();
    rateRow->addWidget(new QLabel("设定角速度:"));
    m_steerRateSlider = new QSlider(Qt::Horizontal);
    m_steerRateSlider->setRange(50, 180);
    m_steerRateSlider->setValue(100);
    m_steerRateSpin = new QSpinBox();
    m_steerRateSpin->setRange(50, 180);
    m_steerRateSpin->setValue(100);
    m_steerRateSpin->setSuffix("°/s");
    rateRow->addWidget(m_steerRateSlider, 1);
    rateRow->addWidget(m_steerRateSpin);
    lay->addLayout(rateRow);

    connect(m_steerRateSlider, &QSlider::valueChanged, this, [this](int v) {
        {
            QSignalBlocker b(m_steerRateSpin);
            m_steerRateSpin->setValue(v);
        }
        m_client->sendSteerRate(v);
    });
    connect(m_steerRateSpin, QOverload<int>::of(&QSpinBox::valueChanged), this, [this](int v) {
        {
            QSignalBlocker b(m_steerRateSlider);
            m_steerRateSlider->setValue(v);
        }
        m_client->sendSteerRate(v);
    });

    // 快捷按钮
    auto *btnRow = new QHBoxLayout();
    const QPair<QString, int> presets[] = {
        {"左满200", 200}, {"左60", 60}, {"回中0", 0}, {"右60", -60}, {"右满-200", -200}
    };
    for (const auto &pr : presets) {
        auto *btn = new QPushButton(pr.first);
        connect(btn, &QPushButton::clicked, this, [this, deg = pr.second]() {
            {
                QSignalBlocker b1(m_steerSlider), b2(m_steerSpin);
                m_steerSlider->setValue(deg);
                m_steerSpin->setValue(deg);
            }
            m_kbSteerDeg = static_cast<double>(deg);
            m_client->sendSteerAngle(deg);
        });
        btnRow->addWidget(btn);
    }
    auto *btnDis = new QPushButton("禁用");
    btnDis->setObjectName("btnWarn");
    connect(btnDis, &QPushButton::clicked, this, [this]() {
        m_kbSteerDeg = 0.0;
        m_client->sendSteerDisable();
    });
    btnRow->addWidget(btnDis);
    lay->addLayout(btnRow);

    return box;
}

QWidget *MainWindow::buildDriveCard() {
    auto *box = new QGroupBox("驱动控制台 (0x12A | W/↑ 行驶, N/P/R 切档)");
    auto *lay = new QVBoxLayout(box);
    lay->setSpacing(6);

    m_lblDriveStatus = new QLabel("状态: 禁用 | 档位: N档 | 斜坡输出: 0 rpm");
    m_lblDriveStatus->setStyleSheet("color: #94A3B8; font-size: 11px;");
    lay->addWidget(m_lblDriveStatus);

    // 档位按钮（含 N / D / R / P 四档）
    auto *gearRow = new QHBoxLayout();
    gearRow->addWidget(new QLabel("档位:"));
    m_btnGearN = new QPushButton("N 空档 [N]");
    m_btnGearD = new QPushButton("D 前进 [F]");
    m_btnGearR = new QPushButton("R 倒车 [R]");
    m_btnGearP = new QPushButton("P 驻车 [P]");
    connect(m_btnGearN, &QPushButton::clicked, this, [this]() { applyGearSwitchPriority(0); });
    connect(m_btnGearD, &QPushButton::clicked, this, [this]() { applyGearSwitchPriority(1); });
    connect(m_btnGearR, &QPushButton::clicked, this, [this]() { applyGearSwitchPriority(2); });
    connect(m_btnGearP, &QPushButton::clicked, this, [this]() { applyGearSwitchPriority(3); });
    gearRow->addWidget(m_btnGearN);
    gearRow->addWidget(m_btnGearD);
    gearRow->addWidget(m_btnGearR);
    gearRow->addWidget(m_btnGearP);
    lay->addLayout(gearRow);

    // 电机速度设定滑块（默认 150 rpm ≈ 0.18 m/s，供 W/↑ 直接调用；行驶中拖动实时调速）
    auto *rpmRow = new QHBoxLayout();
    rpmRow->addWidget(new QLabel("设定电机速度:"));
    m_driveSlider = new QSlider(Qt::Horizontal);
    m_driveSlider->setRange(0, 500);
    m_driveSlider->setValue(150);
    m_driveSpin = new QSpinBox();
    m_driveSpin->setRange(0, 500);
    m_driveSpin->setValue(150);
    m_driveSpin->setSuffix(" rpm");
    rpmRow->addWidget(m_driveSlider, 1);
    rpmRow->addWidget(m_driveSpin);
    lay->addLayout(rpmRow);

    connect(m_driveSlider, &QSlider::valueChanged, this, [this](int v) {
        {
            QSignalBlocker b(m_driveSpin);
            m_driveSpin->setValue(v);
        }
        // 若当前正在行驶，实时同步更新电机速度；静止时仅修改预设速度不意外窜车
        if (m_kbDriving || m_curDriveActive) {
            m_client->sendDriveRpm(v, false);
        }
    });
    connect(m_driveSpin, QOverload<int>::of(&QSpinBox::valueChanged), this, [this](int v) {
        {
            QSignalBlocker b(m_driveSlider);
            m_driveSlider->setValue(v);
        }
        if (m_kbDriving || m_curDriveActive) {
            m_client->sendDriveRpm(v, false);
        }
    });

    // 快捷按钮
    auto *btnRow = new QHBoxLayout();
    auto *btnStop = new QPushButton("缓停 0");
    connect(btnStop, &QPushButton::clicked, this, [this]() {
        m_kbDriving = false;
        m_client->sendDriveRpm(0, false);
    });
    btnRow->addWidget(btnStop);

    const QPair<QString, int> presets[] = {
        {"150 rpm", 150}, {"250 rpm", 250}, {"350 rpm", 350}
    };
    for (const auto &pr : presets) {
        auto *btn = new QPushButton(pr.first);
        connect(btn, &QPushButton::clicked, this, [this, rpm = pr.second]() {
            {
                QSignalBlocker b1(m_driveSlider), b2(m_driveSpin);
                m_driveSlider->setValue(rpm);
                m_driveSpin->setValue(rpm);
            }
            if (m_kbDriving || m_curDriveActive) {
                m_client->sendDriveRpm(rpm, false);
            }
        });
        btnRow->addWidget(btn);
    }

    auto *btnGo = new QPushButton("▶ 执行");
    connect(btnGo, &QPushButton::clicked, this, [this]() {
        m_client->sendDriveRpm(m_driveSpin->value(), false);
    });
    btnRow->addWidget(btnGo);

    auto *btnDis = new QPushButton("禁用归N");
    btnDis->setObjectName("btnWarn");
    connect(btnDis, &QPushButton::clicked, this, [this]() {
        m_kbDriving = false;
        m_client->sendDriveDisable();
    });
    btnRow->addWidget(btnDis);
    lay->addLayout(btnRow);

    return box;
}

QWidget *MainWindow::buildBrakeCard() {
    auto *box = new QGroupBox("制动控制台 (0x13A | S/↓ 减速)");
    auto *lay = new QVBoxLayout(box);
    lay->setSpacing(6);

    m_lblBrakeStatus = new QLabel("状态: 禁用 | 目标: 0 bar | 斜坡输出: 0 bar");
    m_lblBrakeStatus->setStyleSheet("color: #94A3B8; font-size: 11px;");
    lay->addWidget(m_lblBrakeStatus);

    auto *barRow = new QHBoxLayout();
    barRow->addWidget(new QLabel("目标压力:"));
    m_brakeSlider = new QSlider(Qt::Horizontal);
    m_brakeSlider->setRange(0, 30);
    m_brakeSlider->setValue(0);
    m_brakeSpin = new QSpinBox();
    m_brakeSpin->setRange(0, 30);
    m_brakeSpin->setSuffix(" bar");
    barRow->addWidget(m_brakeSlider, 1);
    barRow->addWidget(m_brakeSpin);
    lay->addLayout(barRow);

    connect(m_brakeSlider, &QSlider::valueChanged, this, [this](int v) {
        {
            QSignalBlocker b(m_brakeSpin);
            m_brakeSpin->setValue(v);
        }
        m_client->sendBrakePressure(v);
    });
    connect(m_brakeSpin, QOverload<int>::of(&QSpinBox::valueChanged), this, [this](int v) {
        {
            QSignalBlocker b(m_brakeSlider);
            m_brakeSlider->setValue(v);
        }
        m_client->sendBrakePressure(v);
    });

    auto *btnRow = new QHBoxLayout();
    const QPair<QString, int> presets[] = {
        {"泄压 0", 0}, {"5 bar", 5}, {"10 bar", 10}, {"20 bar", 20}, {"30 bar", 30}
    };
    for (const auto &pr : presets) {
        auto *btn = new QPushButton(pr.first);
        connect(btn, &QPushButton::clicked, this, [this, bar = pr.second]() {
            {
                QSignalBlocker b1(m_brakeSlider), b2(m_brakeSpin);
                m_brakeSlider->setValue(bar);
                m_brakeSpin->setValue(bar);
            }
            m_client->sendBrakePressure(bar);
        });
        btnRow->addWidget(btn);
    }
    auto *btnDis = new QPushButton("禁用");
    btnDis->setObjectName("btnWarn");
    connect(btnDis, &QPushButton::clicked, this, [this]() {
        m_kbBraking = false;
        {
            QSignalBlocker b1(m_brakeSlider), b2(m_brakeSpin);
            m_brakeSlider->setValue(0);
            m_brakeSpin->setValue(0);
        }
        m_client->sendBrakeDisable();
    });
    btnRow->addWidget(btnDis);
    lay->addLayout(btnRow);

    return box;
}

QWidget *MainWindow::buildLightBar() {
    auto *bar = new QFrame();
    bar->setObjectName("card");
    auto *lay = new QHBoxLayout(bar);
    lay->setContentsMargins(10, 5, 10, 5);
    lay->setSpacing(6);

    lay->addWidget(new QLabel("灯光与喇叭 (0x14A):"));

    auto addTurnBtn = [&](const QString &text, int val) {
        auto *b = new QPushButton(text);
        connect(b, &QPushButton::clicked, this, [this, val]() {
            m_turnLight = val;
            m_client->sendLightControl(m_turnLight, m_beamLight, m_horn);
        });
        lay->addWidget(b);
    };
    addTurnBtn("转向灯关", 0);
    addTurnBtn("◀ 左转", 1);
    addTurnBtn("右转 ▶", 2);
    addTurnBtn("⚠ 双闪", 3);

    lay->addSpacing(10);
    auto addBeamBtn = [&](const QString &text, int val) {
        auto *b = new QPushButton(text);
        connect(b, &QPushButton::clicked, this, [this, val]() {
            m_beamLight = val;
            m_client->sendLightControl(m_turnLight, m_beamLight, m_horn);
        });
        lay->addWidget(b);
    };
    addBeamBtn("大灯关", 0);
    addBeamBtn("近光灯", 1);
    addBeamBtn("远光灯", 2);

    lay->addSpacing(10);
    auto *btnHorn = new QPushButton("🔊 喇叭(按住)");
    connect(btnHorn, &QPushButton::pressed, this, [this]() {
        m_horn = 1;
        m_client->sendLightControl(m_turnLight, m_beamLight, m_horn);
    });
    connect(btnHorn, &QPushButton::released, this, [this]() {
        m_horn = 0;
        m_client->sendLightControl(m_turnLight, m_beamLight, m_horn);
    });
    lay->addWidget(btnHorn);

    lay->addStretch();
    m_lblLightStatus = new QLabel("反馈(0x24B): --");
    m_lblLightStatus->setStyleSheet("color: #94A3B8; font-size: 11px;");
    lay->addWidget(m_lblLightStatus);

    return bar;
}

QWidget *MainWindow::buildBottomTabs() {
    auto *tabs = new QTabWidget();

    // Tab 1: 原始 CAN 报文日志
    auto *logPage = new QWidget();
    auto *logLay = new QVBoxLayout(logPage);
    logLay->setContentsMargins(6, 6, 6, 6);
    auto *logTool = new QHBoxLayout();
    auto *btnPause = new QPushButton("暂停滚动");
    btnPause->setCheckable(true);
    connect(btnPause, &QPushButton::toggled, this, [this, btnPause](bool checked) {
        m_logPaused = checked;
        btnPause->setText(checked ? "继续滚动" : "暂停滚动");
    });
    auto *btnClear = new QPushButton("清空日志");
    connect(btnClear, &QPushButton::clicked, this, [this]() { m_canLog->clear(); });
    logTool->addWidget(btnPause);
    logTool->addWidget(btnClear);
    logTool->addStretch();
    logLay->addLayout(logTool);

    m_canLog = new QPlainTextEdit();
    m_canLog->setReadOnly(true);
    m_canLog->setMaximumBlockCount(300);
    m_canLog->setStyleSheet("font-family: monospace; font-size: 11px; background: #0B1120; color: #A5F3FC;");
    logLay->addWidget(m_canLog);
    tabs->addTab(logPage, "原始 CAN 报文日志 (HEX)");

    // Tab 2: 安全软限幅与斜坡参数
    auto *limPage = new QWidget();
    auto *limLay = new QVBoxLayout(limPage);
    limLay->setContentsMargins(10, 8, 10, 8);

    m_chkUnlockLimits = new QCheckBox("解锁安全软限幅与斜坡参数修改（默认锁定保守值，请谨慎调大）");
    limLay->addWidget(m_chkUnlockLimits);

    auto *grid = new QGridLayout();
    m_limDriveRpm = new QSpinBox();
    m_limDriveRpm->setRange(50, 1500);
    m_limDriveRpm->setValue(500);
    m_limDriveRpm->setSuffix(" rpm");

    m_limBrakeBar = new QSpinBox();
    m_limBrakeBar->setRange(5, 50);
    m_limBrakeBar->setValue(30);
    m_limBrakeBar->setSuffix(" bar");

    m_limSteerDeg = new QSpinBox();
    m_limSteerDeg->setRange(30, 200);
    m_limSteerDeg->setValue(200);
    m_limSteerDeg->setSuffix("°");

    m_limSteerRate = new QSpinBox();
    m_limSteerRate->setRange(50, 360);
    m_limSteerRate->setValue(180);
    m_limSteerRate->setSuffix("°/s");

    m_limGearRatio = new QDoubleSpinBox();
    m_limGearRatio->setRange(1.0, 30.0);
    m_limGearRatio->setValue(12.0);
    m_limGearRatio->setSingleStep(0.5);

    m_limDriveRampUp = new QDoubleSpinBox();
    m_limDriveRampUp->setRange(20.0, 600.0);
    m_limDriveRampUp->setValue(150.0);
    m_limDriveRampUp->setSuffix(" rpm/s");

    m_limBrakeRamp = new QDoubleSpinBox();
    m_limBrakeRamp->setRange(5.0, 100.0);
    m_limBrakeRamp->setValue(20.0);
    m_limBrakeRamp->setSuffix(" bar/s");

    m_limSteerRamp = new QDoubleSpinBox();
    m_limSteerRamp->setRange(10.0, 300.0);
    m_limSteerRamp->setValue(100.0);
    m_limSteerRamp->setSuffix("°/s");

    grid->addWidget(new QLabel("驱动转速上限:"), 0, 0);
    grid->addWidget(m_limDriveRpm, 0, 1);
    grid->addWidget(new QLabel("制动压力上限:"), 0, 2);
    grid->addWidget(m_limBrakeBar, 0, 3);
    grid->addWidget(new QLabel("方向盘转角上限:"), 0, 4);
    grid->addWidget(m_limSteerDeg, 0, 5);
    grid->addWidget(new QLabel("转向角速度上限:"), 0, 6);
    grid->addWidget(m_limSteerRate, 0, 7);

    grid->addWidget(new QLabel("转向传动比:"), 1, 0);
    grid->addWidget(m_limGearRatio, 1, 1);
    grid->addWidget(new QLabel("驱动加速斜坡:"), 1, 2);
    grid->addWidget(m_limDriveRampUp, 1, 3);
    grid->addWidget(new QLabel("制动变化斜坡:"), 1, 4);
    grid->addWidget(m_limBrakeRamp, 1, 5);
    grid->addWidget(new QLabel("转向变化斜坡:"), 1, 6);
    grid->addWidget(m_limSteerRamp, 1, 7);
    limLay->addLayout(grid);

    m_btnApplyLimits = new QPushButton("应用并同步到网关");
    m_btnApplyLimits->setFixedWidth(180);
    connect(m_btnApplyLimits, &QPushButton::clicked, this, &MainWindow::onApplyLimits);
    limLay->addWidget(m_btnApplyLimits);
    limLay->addStretch();

    auto setLimitsEditable = [this](bool en) {
        m_limDriveRpm->setEnabled(en);
        m_limBrakeBar->setEnabled(en);
        m_limSteerDeg->setEnabled(en);
        m_limSteerRate->setEnabled(en);
        m_limGearRatio->setEnabled(en);
        m_limDriveRampUp->setEnabled(en);
        m_limBrakeRamp->setEnabled(en);
        m_limSteerRamp->setEnabled(en);
        m_btnApplyLimits->setEnabled(en);
    };
    setLimitsEditable(false);
    connect(m_chkUnlockLimits, &QCheckBox::toggled, this, setLimitsEditable);

    tabs->addTab(limPage, "安全软限幅与斜坡参数");
    return tabs;
}

void MainWindow::onConnectionChanged(bool online) {
    if (online) {
        m_lblConn->setText("● 在线");
        m_lblConn->setStyleSheet("color: #10B981; font-weight: bold; font-size: 13px;");
    } else {
        m_lblConn->setText("● 离线");
        m_lblConn->setStyleSheet("color: #EF4444; font-weight: bold; font-size: 13px;");
    }
}

void MainWindow::onCommandReply(bool ok, const QString &message) {
    m_lblReply->setText((ok ? "✅ " : "❌ ") + message);
}

void MainWindow::onToggleRecord() {
    if (m_client->isRecording()) {
        const QString path = m_client->currentRecordPath();
        const int rows = m_client->recordedRows();
        m_client->stopRecording();
        m_btnRecord->setText("● 录制 CSV");
        m_btnRecord->setStyleSheet("");
        m_lblReply->setText(QString("✅ 录制已停止（共 %1 行），已保存至：%2").arg(rows).arg(path));
    } else {
        const QString ts = QDateTime::currentDateTime().toString("yyyyMMdd_HHmmss");
        const QString path = QString("logs/chassis_%1.csv").arg(ts);
        if (m_client->startRecording(path)) {
            m_btnRecord->setText("■ 停止录制");
            m_btnRecord->setStyleSheet("background-color: #DC2626; color: white; font-weight: bold;");
            m_lblReply->setText(QString("🔴 正在录制 B 类数据至：%1").arg(path));
        } else {
            m_lblReply->setText("❌ 创建 CSV 文件失败");
        }
    }
}

void MainWindow::onApplyLimits() {
    QJsonObject lim;
    lim["max_drive_rpm"] = m_limDriveRpm->value();
    lim["max_brake_bar"] = m_limBrakeBar->value();
    lim["max_steer_deg"] = m_limSteerDeg->value();
    lim["max_steer_rate"] = m_limSteerRate->value();
    lim["steer_gear_ratio"] = m_limGearRatio->value();
    lim["drive_ramp_up"] = m_limDriveRampUp->value();
    lim["brake_ramp"] = m_limBrakeRamp->value();
    lim["steer_ramp"] = m_limSteerRamp->value();
    m_client->sendLimits(lim);
}

void MainWindow::onTelemetryUpdated(const TelemetryData &d) {
    m_curDriveActive = (d.driveEnabled && d.driveTarget > 0.5);
    m_currentGear = d.cmdGear;

    if (d.hasVeh) {
        m_lblMode->setText(QString("模式: %1").arg(d.vehModeText));
        m_lblMode->setStyleSheet(
            d.vehMode == 3
                ? "background: #065F46; color: #A7F3D0; padding: 3px 8px; border-radius: 4px; font-weight: bold;"
                : "background: #78350F; color: #FDE68A; padding: 3px 8px; border-radius: 4px; font-weight: bold;");

        m_lblGear->setText(QString("档位: %1").arg(d.vehGearText));
        m_lblFault->setText(QString("故障: %1").arg(d.vehFaultText));
        m_lblFault->setStyleSheet(
            d.vehFault == 0
                ? "background: #1E293B; color: #10B981; padding: 3px 8px; border-radius: 4px; font-weight: bold;"
                : "background: #991B1B; color: #FECACA; padding: 3px 8px; border-radius: 4px; font-weight: bold;");
        m_lblBatt->setText(QString("电池: %1V").arg(d.battV));
        m_socBar->setValue(std::clamp(d.battSoc, 0, 100));
    }

    m_lblHz->setText(QString("20B:%1 | 21B:%2 | 22B:%3 | 23B:%4 Hz")
                         .arg(d.hz20B, 0, 'f', 0)
                         .arg(d.hz21B, 0, 'f', 0)
                         .arg(d.hz22B, 0, 'f', 0)
                         .arg(d.hz23B, 0, 'f', 0));

    if (!m_limitsSynced || !m_chkUnlockLimits->isChecked()) {
        m_limitsSynced = true;
        if (m_driveSlider->maximum() != d.maxDriveRpm) {
            QSignalBlocker b1(m_driveSlider), b2(m_driveSpin);
            m_driveSlider->setRange(0, d.maxDriveRpm);
            m_driveSpin->setRange(0, d.maxDriveRpm);
        }
        if (m_brakeSlider->maximum() != d.maxBrakeBar) {
            QSignalBlocker b1(m_brakeSlider), b2(m_brakeSpin);
            m_brakeSlider->setRange(0, d.maxBrakeBar);
            m_brakeSpin->setRange(0, d.maxBrakeBar);
        }
        if (m_steerSlider->maximum() != d.maxSteerDeg) {
            QSignalBlocker b1(m_steerSlider), b2(m_steerSpin);
            m_steerSlider->setRange(-d.maxSteerDeg, d.maxSteerDeg);
            m_steerSpin->setRange(-d.maxSteerDeg, d.maxSteerDeg);
        }
        if (m_steerRateSlider->maximum() != d.maxSteerRate) {
            QSignalBlocker b1(m_steerRateSlider), b2(m_steerRateSpin);
            m_steerRateSlider->setRange(50, d.maxSteerRate);
            m_steerRateSpin->setRange(50, d.maxSteerRate);
        }
    }

    m_speedGauge->setData(d.speedMps, d.motorRpm, d.driveTarget, d.maxDriveRpm);
    m_steerWheel->setData(d.steerAngleDeg, d.steerTarget, d.wheelAngleDeg, d.steerEnabled);
    m_brakeBar->setData(d.brakePressureBar, d.brakeTarget, d.maxBrakeBar, d.brakeLight != 0, d.brakeEnabled);
    m_waveform->pushSample(d.speedMps, d.motorRpm, d.steerAngleDeg, d.brakePressureBar);

    m_lblSteerStatus->setText(QString("使能:%1 | 目标:%2° | 斜坡输出:%3° | 实际:%4° (前轮≈%5°)")
                                  .arg(d.steerEnabled ? "开" : "关")
                                  .arg(d.steerTarget, 0, 'f', 0)
                                  .arg(d.steerCurrent, 0, 'f', 0)
                                  .arg(d.steerAngleDeg)
                                  .arg(d.wheelAngleDeg, 0, 'f', 1));

    const char *gearArr[] = {"N档", "D档", "R档", "P档"};
    const QString gearTxt = gearArr[std::clamp(d.cmdGear, 0, 3)];
    m_lblDriveStatus->setText(QString("使能:%1 | 指令档位:%2 | 目标:%3 | 斜坡:%4 | 实际:%5 rpm")
                                  .arg(d.driveEnabled ? "开" : "关")
                                  .arg(gearTxt)
                                  .arg(d.driveTarget, 0, 'f', 0)
                                  .arg(d.driveCurrent, 0, 'f', 0)
                                  .arg(d.motorRpm));

    m_lblBrakeStatus->setText(QString("使能:%1 | 目标:%2 bar | 斜坡:%3 bar | 实际:%4 bar")
                                  .arg(d.brakeEnabled ? "开" : "关")
                                  .arg(d.brakeTarget, 0, 'f', 0)
                                  .arg(d.brakeCurrent, 0, 'f', 0)
                                  .arg(d.brakePressureBar));

    auto styleGear = [](QPushButton *b, bool active) {
        if (!b) return;
        b->setStyleSheet(active ? "background: #0284C7; color: white; font-weight: bold;" : "");
    };
    styleGear(m_btnGearN, d.cmdGear == 0);
    styleGear(m_btnGearD, d.cmdGear == 1);
    styleGear(m_btnGearR, d.cmdGear == 2);
    styleGear(m_btnGearP, d.cmdGear == 3);

    if (d.hasLight) {
        const char *turnStr[] = {"关", "左转", "右转", "双闪"};
        const char *beamStr[] = {"关", "近光", "远光"};
        m_lblLightStatus->setText(QString("反馈(0x24B): 转向灯=%1 | 大灯=%2 | 喇叭=%3")
                                      .arg(turnStr[std::clamp(d.lightTurn, 0, 3)])
                                      .arg(beamStr[std::clamp(d.lightBeam, 0, 2)])
                                      .arg(d.lightHorn ? "响" : "关"));
    }

    if (!m_logPaused && !d.frames.isEmpty()) {
        for (const QString &line : d.frames) {
            m_canLog->appendPlainText(line);
        }
    }
}
