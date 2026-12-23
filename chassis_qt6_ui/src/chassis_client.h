#pragma once

#include <QFile>
#include <QJsonObject>
#include <QObject>
#include <QStringList>
#include <QTextStream>
#include <QTimer>
#include <QUdpSocket>

struct TelemetryData {
    double ts = 0.0;

    // 0x20B 整车
    bool hasVeh = false;
    int vehMode = 0;
    QString vehModeText = "--";
    int vehGear = 0;
    QString vehGearText = "N档";
    int vehFault = 0;
    QString vehFaultText = "无故障";
    int battV = 0;
    int battSoc = 0;

    // 0x21B 转向
    bool hasSteer = false;
    int steerMode = 0;
    int steerAngleDeg = 0;
    int steerRawU16 = 0;
    double wheelAngleDeg = 0.0;
    int steerRateDegS = 0;
    int steerFault = 0;

    // 0x22B 驱动
    bool hasDrive = false;
    int driveMode = 0;
    int driveFault = 0;
    double speedMps = 0.0;
    double speedKmh = 0.0;
    int motorRpm = 0;

    // 0x23B 制动
    bool hasBrake = false;
    int brakeMode = 0;
    int brakePressureBar = 0;
    int brakeFault = 0;
    int brakeLight = 0;

    // 0x24B 灯光
    bool hasLight = false;
    int lightTurn = 0;
    int lightBeam = 0;
    int lightHorn = 0;

    // 网关当前控制状态
    int cmdGear = 0;
    bool brakeEnabled = false;
    double brakeTarget = 0.0;
    double brakeCurrent = 0.0;
    bool steerEnabled = false;
    double steerTarget = 0.0;
    double steerCurrent = 0.0;
    int steerRateTarget = 100;
    bool driveEnabled = false;
    double driveTarget = 0.0;
    double driveCurrent = 0.0;

    // 限幅参数
    int maxDriveRpm = 500;
    int maxBrakeBar = 30;
    int maxSteerDeg = 200;
    int maxSteerRate = 180;
    double steerGearRatio = 12.0;
    double driveRampUp = 150.0;
    double driveRampDown = 400.0;
    double brakeRamp = 20.0;
    double steerRamp = 60.0;

    // 频率与原始帧
    double hz20B = 0.0;
    double hz21B = 0.0;
    double hz22B = 0.0;
    double hz23B = 0.0;
    QStringList frames;
};

class ChassisClient : public QObject {
    Q_OBJECT
public:
    explicit ChassisClient(QObject *parent = nullptr);
    ~ChassisClient() override;

    bool startListening(quint16 telemetryPort = 8766);

    // 控制指令发送（发往 127.0.0.1:8765）
    void sendBrakePressure(int bar);
    void sendBrakeDisable();

    void sendSteerAngle(int deg);
    void sendSteerRate(int rateDegS);
    void sendSteerDisable();

    void sendDriveGear(int gear);
    void sendDriveRpm(int rpm, bool autoGearD = false);
    void sendDriveDisable();

    void sendLightControl(int turnLight, int beamLight, int horn);
    void sendLightDisable();

    void sendEStop(int brakeBar = 20);
    void sendReleaseAll();
    void sendLimits(const QJsonObject &limitsObj);

    // CSV 录制
    bool startRecording(const QString &filePath);
    void stopRecording();
    bool isRecording() const { return m_recording; }
    QString currentRecordPath() const { return m_recordPath; }
    int recordedRows() const { return m_recordedRows; }

signals:
    void telemetryUpdated(const TelemetryData &data);
    void connectionChanged(bool online);
    void commandReply(bool ok, const QString &message);

private slots:
    void onTelemetryReadyRead();
    void onCmdReplyReadyRead();
    void onWatchdogTimeout();

private:
    void sendCommand(const QJsonObject &obj);
    void writeCsvRow(const TelemetryData &d);

    QUdpSocket *m_telSock = nullptr;
    QUdpSocket *m_cmdSock = nullptr;
    QTimer *m_watchdog = nullptr;
    bool m_online = false;

    bool m_recording = false;
    QString m_recordPath;
    QFile m_csvFile;
    QTextStream m_csvStream;
    int m_recordedRows = 0;
};
