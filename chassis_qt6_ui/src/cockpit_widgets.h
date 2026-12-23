#pragma once

#include <QWidget>
#include <deque>

class SpeedGaugeWidget : public QWidget {
    Q_OBJECT
public:
    explicit SpeedGaugeWidget(QWidget *parent = nullptr);
    void setData(double speedMps, int motorRpm, double targetRpm, int maxRpm);

protected:
    void paintEvent(QPaintEvent *event) override;

private:
    double m_speedMps = 0.0;
    int m_motorRpm = 0;
    double m_targetRpm = 0.0;
    int m_maxRpm = 500;
};

class SteeringWheelWidget : public QWidget {
    Q_OBJECT
public:
    explicit SteeringWheelWidget(QWidget *parent = nullptr);
    void setData(double actualDeg, double targetDeg, double wheelDeg, bool enabled);

protected:
    void paintEvent(QPaintEvent *event) override;

private:
    double m_actualDeg = 0.0;
    double m_targetDeg = 0.0;
    double m_wheelDeg = 0.0;
    bool m_enabled = false;
};

class BrakeBarWidget : public QWidget {
    Q_OBJECT
public:
    explicit BrakeBarWidget(QWidget *parent = nullptr);
    void setData(int actualBar, double targetBar, int maxBar, bool brakeLight, bool enabled);

protected:
    void paintEvent(QPaintEvent *event) override;

private:
    int m_actualBar = 0;
    double m_targetBar = 0.0;
    int m_maxBar = 30;
    bool m_brakeLight = false;
    bool m_enabled = false;
};

class WaveformWidget : public QWidget {
    Q_OBJECT
public:
    explicit WaveformWidget(QWidget *parent = nullptr);
    void pushSample(double speedMps, double rpm, double steerDeg, double brakeBar);
    void clear();

    void setPaused(bool paused);
    bool isPaused() const { return m_paused; }
    void setScrollPos(int pos);
    void jumpToLatest();
    int maxScrollPos() const;
    int scrollPos() const { return m_scrollPos; }
    int totalSamples() const { return static_cast<int>(m_samples.size()); }

signals:
    void viewStateChanged(bool paused, int scrollPos, int maxScroll, int totalSamples);

protected:
    void paintEvent(QPaintEvent *event) override;
    void mousePressEvent(QMouseEvent *event) override;
    void mouseMoveEvent(QMouseEvent *event) override;
    void mouseReleaseEvent(QMouseEvent *event) override;
    void leaveEvent(QEvent *event) override;
    void wheelEvent(QWheelEvent *event) override;

private:
    void emitViewState();

    struct Sample {
        double speedMps = 0.0;
        double rpm = 0.0;
        double steerDeg = 0.0;
        double brakeBar = 0.0;
    };
    std::deque<Sample> m_samples;
    static constexpr size_t kWindowSamples = 240;  // 当前视窗显示 ~12 秒 @ 20Hz
    static constexpr size_t kMaxHistory = 6000;    // 最多缓存 ~5 分钟历史 @ 20Hz

    bool m_paused = false;
    int m_scrollPos = 0;       // 视窗左端对应的样本索引 [0, maxScrollPos()]
    bool m_dragging = false;
    int m_dragStartX = 0;
    int m_dragStartScroll = 0;
    int m_hoverX = -1;
};
