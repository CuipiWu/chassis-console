#include "chassis_client.h"

#include <QDateTime>
#include <QDir>
#include <QFileInfo>
#include <QHostAddress>
#include <QJsonArray>
#include <QJsonDocument>

namespace {
constexpr char kGatewayHost[] = "127.0.0.1";
constexpr quint16 kGatewayCmdPort = 8765;
}

ChassisClient::ChassisClient(QObject *parent)
    : QObject(parent),
      m_telSock(new QUdpSocket(this)),
      m_cmdSock(new QUdpSocket(this)),
      m_watchdog(new QTimer(this)) {
    connect(m_telSock, &QUdpSocket::readyRead, this, &ChassisClient::onTelemetryReadyRead);
    connect(m_cmdSock, &QUdpSocket::readyRead, this, &ChassisClient::onCmdReplyReadyRead);

    m_watchdog->setInterval(1200);
    m_watchdog->setSingleShot(true);
    connect(m_watchdog, &QTimer::timeout, this, &ChassisClient::onWatchdogTimeout);
}

ChassisClient::~ChassisClient() {
    stopRecording();
}

bool ChassisClient::startListening(quint16 telemetryPort) {
    if (m_cmdSock->state() != QAbstractSocket::BoundState) {
        m_cmdSock->bind(QHostAddress::LocalHost, 0);
    }
    return m_telSock->bind(
        QHostAddress::LocalHost,
        telemetryPort,
        QUdpSocket::ShareAddress | QUdpSocket::ReuseAddressHint);
}

void ChassisClient::sendCommand(const QJsonObject &obj) {
    if (m_cmdSock->state() != QAbstractSocket::BoundState) {
        m_cmdSock->bind(QHostAddress::LocalHost, 0);
    }
    const QByteArray data = QJsonDocument(obj).toJson(QJsonDocument::Compact);
    m_cmdSock->writeDatagram(data, QHostAddress(kGatewayHost), kGatewayCmdPort);
}

void ChassisClient::sendBrakePressure(int bar) {
    sendCommand({{"module", "brake"}, {"action", "set_pressure"}, {"pressure_bar", bar}});
}

void ChassisClient::sendBrakeDisable() {
    sendCommand({{"module", "brake"}, {"action", "disable"}});
}

void ChassisClient::sendSteerAngle(int deg) {
    sendCommand({{"module", "steer"}, {"action", "set_angle"}, {"angle_deg", deg}});
}

void ChassisClient::sendSteerRate(int rateDegS) {
    sendCommand({{"module", "steer"}, {"action", "set_rate"}, {"rate_deg_s", rateDegS}});
}

void ChassisClient::sendSteerDisable() {
    sendCommand({{"module", "steer"}, {"action", "disable"}});
}

void ChassisClient::sendDriveGear(int gear) {
    sendCommand({{"module", "drive"}, {"action", "set_gear"}, {"gear", gear}});
}

void ChassisClient::sendDriveRpm(int rpm, bool autoGearD) {
    sendCommand({
        {"module", "drive"},
        {"action", "set_rpm"},
        {"rpm", rpm},
        {"auto_gear_d", autoGearD},
    });
}

void ChassisClient::sendDriveDisable() {
    sendCommand({{"module", "drive"}, {"action", "disable"}});
}

void ChassisClient::sendLightControl(int turnLight, int beamLight, int horn) {
    sendCommand({
        {"module", "light"},
        {"action", "set"},
        {"turn_light", turnLight},
        {"beam_light", beamLight},
        {"horn", horn},
    });
}

void ChassisClient::sendLightDisable() {
    sendCommand({{"module", "light"}, {"action", "disable"}});
}

void ChassisClient::sendEStop(int brakeBar) {
    sendCommand({{"module", "system"}, {"action", "estop"}, {"brake_bar", brakeBar}});
}

void ChassisClient::sendReleaseAll() {
    sendCommand({{"module", "system"}, {"action", "release_all"}});
}

void ChassisClient::sendLimits(const QJsonObject &limitsObj) {
    QJsonObject payload = limitsObj;
    payload["module"] = "system";
    payload["action"] = "set_limits";
    sendCommand(payload);
}

bool ChassisClient::startRecording(const QString &filePath) {
    stopRecording();
    QFileInfo fi(filePath);
    QDir().mkpath(fi.absolutePath());
    m_csvFile.setFileName(filePath);
    if (!m_csvFile.open(QIODevice::WriteOnly | QIODevice::Text | QIODevice::Truncate)) {
        return false;
    }
    m_csvStream.setDevice(&m_csvFile);
    m_csvStream << "timestamp,veh_mode,veh_gear,veh_fault,batt_v,soc,"
                   "steer_angle_deg,wheel_angle_deg,steer_rate_deg_s,"
                   "speed_mps,motor_rpm,brake_bar,brake_light,"
                   "cmd_steer_deg,cmd_drive_rpm,cmd_brake_bar\n";
    m_csvStream.flush();
    m_recordPath = filePath;
    m_recordedRows = 0;
    m_recording = true;
    return true;
}

void ChassisClient::stopRecording() {
    if (m_recording) {
        m_csvStream.flush();
        m_csvFile.close();
        m_recording = false;
    }
}

void ChassisClient::writeCsvRow(const TelemetryData &d) {
    if (!m_recording) {
        return;
    }
    m_csvStream << QString::number(d.ts, 'f', 3) << ','
                << d.vehMode << ',' << d.vehGear << ',' << d.vehFault << ','
                << d.battV << ',' << d.battSoc << ','
                << d.steerAngleDeg << ',' << QString::number(d.wheelAngleDeg, 'f', 2) << ','
                << d.steerRateDegS << ','
                << QString::number(d.speedMps, 'f', 3) << ',' << d.motorRpm << ','
                << d.brakePressureBar << ',' << d.brakeLight << ','
                << QString::number(d.steerCurrent, 'f', 1) << ','
                << QString::number(d.driveCurrent, 'f', 1) << ','
                << QString::number(d.brakeCurrent, 'f', 1) << '\n';
    ++m_recordedRows;
    if (m_recordedRows % 20 == 0) {
        m_csvStream.flush();
    }
}

void ChassisClient::onCmdReplyReadyRead() {
    while (m_cmdSock->hasPendingDatagrams()) {
        QByteArray buf(static_cast<int>(m_cmdSock->pendingDatagramSize()), Qt::Uninitialized);
        m_cmdSock->readDatagram(buf.data(), buf.size());
        QJsonParseError err{};
        const QJsonDocument doc = QJsonDocument::fromJson(buf, &err);
        if (err.error == QJsonParseError::NoError && doc.isObject()) {
            const QJsonObject o = doc.object();
            emit commandReply(o.value("ok").toBool(false), o.value("message").toString());
        }
    }
}

void ChassisClient::onWatchdogTimeout() {
    if (m_online) {
        m_online = false;
        emit connectionChanged(false);
    }
}

void ChassisClient::onTelemetryReadyRead() {
    QByteArray latestBuf;
    while (m_telSock->hasPendingDatagrams()) {
        latestBuf.resize(static_cast<int>(m_telSock->pendingDatagramSize()));
        m_telSock->readDatagram(latestBuf.data(), latestBuf.size());
    }
    if (latestBuf.isEmpty()) {
        return;
    }

    QJsonParseError err{};
    const QJsonDocument doc = QJsonDocument::fromJson(latestBuf, &err);
    if (err.error != QJsonParseError::NoError || !doc.isObject()) {
        return;
    }

    if (!m_online) {
        m_online = true;
        emit connectionChanged(true);
    }
    m_watchdog->start();

    const QJsonObject root = doc.object();
    TelemetryData d;
    d.ts = root.value("ts").toDouble();

    if (root.value("veh").isObject()) {
        const QJsonObject v = root.value("veh").toObject();
        d.hasVeh = true;
        d.vehMode = v.value("mode").toInt();
        d.vehModeText = v.value("mode_text").toString("--");
        d.vehGear = v.value("gear").toInt();
        d.vehGearText = v.value("gear_text").toString("N档");
        d.vehFault = v.value("fault").toInt();
        d.vehFaultText = v.value("fault_text").toString("无故障");
        d.battV = v.value("batt_v").toInt();
        d.battSoc = v.value("soc").toInt();
    }

    if (root.value("steer").isObject()) {
        const QJsonObject s = root.value("steer").toObject();
        d.hasSteer = true;
        d.steerMode = s.value("mode").toInt();
        d.steerAngleDeg = s.value("angle_deg").toInt();
        d.steerRawU16 = s.value("raw_u16").toInt();
        d.wheelAngleDeg = s.value("wheel_deg").toDouble();
        d.steerRateDegS = s.value("rate_deg_s").toInt();
        d.steerFault = s.value("fault").toInt();
    }

    if (root.value("drive").isObject()) {
        const QJsonObject dr = root.value("drive").toObject();
        d.hasDrive = true;
        d.driveMode = dr.value("mode").toInt();
        d.driveFault = dr.value("fault").toInt();
        d.speedMps = dr.value("speed_mps").toDouble();
        d.speedKmh = dr.value("speed_kmh").toDouble();
        d.motorRpm = dr.value("motor_rpm").toInt();
    }

    if (root.value("brake").isObject()) {
        const QJsonObject b = root.value("brake").toObject();
        d.hasBrake = true;
        d.brakeMode = b.value("mode").toInt();
        d.brakePressureBar = b.value("pressure_bar").toInt();
        d.brakeFault = b.value("fault").toInt();
        d.brakeLight = b.value("light").toInt();
    }

    if (root.value("light").isObject()) {
        const QJsonObject l = root.value("light").toObject();
        d.hasLight = true;
        d.lightTurn = l.value("turn").toInt();
        d.lightBeam = l.value("beam").toInt();
        d.lightHorn = l.value("horn").toInt();
    }

    if (root.value("cmd").isObject()) {
        const QJsonObject c = root.value("cmd").toObject();
        d.cmdGear = c.value("gear").toInt();
        d.brakeEnabled = c.value("brake_enabled").toBool();
        d.brakeTarget = c.value("brake_target").toDouble();
        d.brakeCurrent = c.value("brake_current").toDouble();
        d.steerEnabled = c.value("steer_enabled").toBool();
        d.steerTarget = c.value("steer_target").toDouble();
        d.steerCurrent = c.value("steer_current").toDouble();
        d.steerRateTarget = c.value("steer_rate").toInt(100);
        d.driveEnabled = c.value("drive_enabled").toBool();
        d.driveTarget = c.value("drive_target").toDouble();
        d.driveCurrent = c.value("drive_current").toDouble();
    }

    if (root.value("limits").isObject()) {
        const QJsonObject lim = root.value("limits").toObject();
        d.maxDriveRpm = lim.value("max_drive_rpm").toInt(500);
        d.maxBrakeBar = lim.value("max_brake_bar").toInt(30);
        d.maxSteerDeg = lim.value("max_steer_deg").toInt(200);
        d.maxSteerRate = lim.value("max_steer_rate").toInt(180);
        d.steerGearRatio = lim.value("steer_gear_ratio").toDouble(12.0);
        d.driveRampUp = lim.value("drive_ramp_up").toDouble(150.0);
        d.driveRampDown = lim.value("drive_ramp_down").toDouble(400.0);
        d.brakeRamp = lim.value("brake_ramp").toDouble(20.0);
        d.steerRamp = lim.value("steer_ramp").toDouble(60.0);
    }

    if (root.value("rx_hz").isObject()) {
        const QJsonObject hz = root.value("rx_hz").toObject();
        d.hz20B = hz.value("0x20B").toDouble();
        d.hz21B = hz.value("0x21B").toDouble();
        d.hz22B = hz.value("0x22B").toDouble();
        d.hz23B = hz.value("0x23B").toDouble();
    }

    if (root.value("frames").isArray()) {
        for (const QJsonValue &val : root.value("frames").toArray()) {
            d.frames.append(val.toString());
        }
    }

    writeCsvRow(d);
    emit telemetryUpdated(d);
}
