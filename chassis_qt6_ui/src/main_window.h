#pragma once

#include "chassis_client.h"
#include "cockpit_widgets.h"

#include <QCheckBox>
#include <QDoubleSpinBox>
#include <QLabel>
#include <QMainWindow>
#include <QPlainTextEdit>
#include <QProgressBar>
#include <QPushButton>
#include <QScrollBar>
#include <QSet>
#include <QSlider>
#include <QSpinBox>
#include <QTimer>

class MainWindow : public QMainWindow {
    Q_OBJECT
public:
    explicit MainWindow(QWidget *parent = nullptr);
    ~MainWindow() override;

protected:
    void closeEvent(QCloseEvent *event) override;
    bool eventFilter(QObject *watched, QEvent *event) override;

private slots:
    void onTelemetryUpdated(const TelemetryData &d);
    void onConnectionChanged(bool online);
    void onCommandReply(bool ok, const QString &message);
    void onToggleRecord();
    void onApplyLimits();
    void onKeyboardTick();

private:
    void buildUi();
    QWidget *buildTopBar();
    QWidget *buildKeyboardBar();
    QWidget *buildSteerCard();
    QWidget *buildDriveCard();
    QWidget *buildBrakeCard();
    QWidget *buildLightBar();
    QWidget *buildBottomTabs();
    void updateKeyBadges();
    void clearKeyboardState();
    void applyGearSwitchPriority(int gear);

    ChassisClient *m_client = nullptr;

    // 顶部状态栏
    QLabel *m_lblConn = nullptr;
    QLabel *m_lblMode = nullptr;
    QLabel *m_lblGear = nullptr;
    QLabel *m_lblFault = nullptr;
    QLabel *m_lblBatt = nullptr;
    QProgressBar *m_socBar = nullptr;
    QLabel *m_lblHz = nullptr;
    QPushButton *m_btnRecord = nullptr;

    // 仪表与波形
    SpeedGaugeWidget *m_speedGauge = nullptr;
    SteeringWheelWidget *m_steerWheel = nullptr;
    BrakeBarWidget *m_brakeBar = nullptr;
    WaveformWidget *m_waveform = nullptr;
    QPushButton *m_btnWavePause = nullptr;
    QScrollBar *m_waveScroll = nullptr;
    QLabel *m_lblWaveInfo = nullptr;

    // 键盘控制栏与状态
    QLabel *m_keyBadgeW = nullptr;
    QLabel *m_keyBadgeS = nullptr;
    QLabel *m_keyBadgeA = nullptr;
    QLabel *m_keyBadgeD = nullptr;
    QLabel *m_keyBadgeN = nullptr;
    QLabel *m_keyBadgeP = nullptr;
    QLabel *m_keyBadgeR = nullptr;
    QCheckBox *m_chkHoldDrive = nullptr;
    QCheckBox *m_chkAutoCenter = nullptr;
    QTimer *m_kbTimer = nullptr;
    QSet<int> m_pressedKeys;
    bool m_kbDriving = false;
    bool m_kbBraking = false;
    double m_kbSteerDeg = 0.0;
    int m_lastFlashGearKey = 0;

    // 转向控制
    QSlider *m_steerSlider = nullptr;
    QSpinBox *m_steerSpin = nullptr;
    QSlider *m_steerRateSlider = nullptr;
    QSpinBox *m_steerRateSpin = nullptr;
    QLabel *m_lblSteerStatus = nullptr;

    // 驱动控制
    QPushButton *m_btnGearN = nullptr;
    QPushButton *m_btnGearD = nullptr;
    QPushButton *m_btnGearR = nullptr;
    QPushButton *m_btnGearP = nullptr;
    QSlider *m_driveSlider = nullptr;
    QSpinBox *m_driveSpin = nullptr;
    QLabel *m_lblDriveStatus = nullptr;
    bool m_curDriveActive = false;
    int m_currentGear = 0;

    // 制动控制
    QSlider *m_brakeSlider = nullptr;
    QSpinBox *m_brakeSpin = nullptr;
    QLabel *m_lblBrakeStatus = nullptr;

    // 灯光控制状态
    int m_turnLight = 0;
    int m_beamLight = 0;
    int m_horn = 0;
    QLabel *m_lblLightStatus = nullptr;

    // CAN 原始日志
    QPlainTextEdit *m_canLog = nullptr;
    bool m_logPaused = false;

    // 安全限幅面板
    QCheckBox *m_chkUnlockLimits = nullptr;
    QSpinBox *m_limDriveRpm = nullptr;
    QSpinBox *m_limBrakeBar = nullptr;
    QSpinBox *m_limSteerDeg = nullptr;
    QSpinBox *m_limSteerRate = nullptr;
    QDoubleSpinBox *m_limGearRatio = nullptr;
    QDoubleSpinBox *m_limDriveRampUp = nullptr;
    QDoubleSpinBox *m_limBrakeRamp = nullptr;
    QDoubleSpinBox *m_limSteerRamp = nullptr;
    QPushButton *m_btnApplyLimits = nullptr;

    // 底部状态提示
    QLabel *m_lblReply = nullptr;
    bool m_limitsSynced = false;
};
