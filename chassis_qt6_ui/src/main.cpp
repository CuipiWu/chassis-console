#include "main_window.h"

#include <QApplication>

namespace {
const char *kDarkCockpitStyle = R"(
QMainWindow, QWidget {
    background-color: #0F172A;
    color: #E2E8F0;
    font-family: "Noto Sans CJK SC", "Microsoft YaHei", "Sans Serif";
    font-size: 12px;
}
QFrame#topBar, QFrame#card {
    background-color: #111827;
    border: 1px solid #1E293B;
    border-radius: 8px;
}
QGroupBox {
    background-color: #111827;
    border: 1px solid #1E293B;
    border-radius: 8px;
    margin-top: 12px;
    padding: 8px;
    font-weight: bold;
    color: #38BDF8;
}
QGroupBox::title {
    subcontrol-origin: margin;
    left: 10px;
    padding: 0 6px;
}
QLabel#badge {
    background-color: #1E293B;
    color: #E2E8F0;
    padding: 3px 8px;
    border-radius: 4px;
    font-weight: bold;
}
QPushButton {
    background-color: #1E293B;
    color: #E2E8F0;
    border: 1px solid #334155;
    border-radius: 5px;
    padding: 5px 10px;
}
QPushButton:hover {
    background-color: #334155;
    border-color: #38BDF8;
}
QPushButton:pressed {
    background-color: #0284C7;
}
QPushButton#btnWarn {
    background-color: #78350F;
    border-color: #D97706;
    color: #FEF3C7;
}
QPushButton#btnWarn:hover {
    background-color: #B45309;
}
QPushButton#btnEStop {
    background-color: #DC2626;
    border: 2px solid #F87171;
    color: #FFFFFF;
    font-weight: bold;
    font-size: 13px;
    padding: 6px 16px;
    border-radius: 6px;
}
QPushButton#btnEStop:hover {
    background-color: #EF4444;
}
QSlider::groove:horizontal {
    height: 6px;
    background: #1E293B;
    border-radius: 3px;
}
QSlider::handle:horizontal {
    background: #38BDF8;
    width: 16px;
    height: 16px;
    margin: -5px 0;
    border-radius: 8px;
}
QSpinBox, QDoubleSpinBox {
    background-color: #0B1120;
    color: #F8FAFC;
    border: 1px solid #334155;
    border-radius: 4px;
    padding: 3px 6px;
}
QProgressBar {
    background-color: #1E293B;
    border: 1px solid #334155;
    border-radius: 4px;
    text-align: center;
    color: #F8FAFC;
    font-weight: bold;
}
QProgressBar::chunk {
    background-color: #10B981;
    border-radius: 3px;
}
QTabWidget::pane {
    border: 1px solid #1E293B;
    border-radius: 6px;
    background-color: #111827;
}
QTabBar::tab {
    background-color: #1E293B;
    color: #94A3B8;
    padding: 6px 14px;
    border-top-left-radius: 6px;
    border-top-right-radius: 6px;
    margin-right: 2px;
}
QTabBar::tab:selected {
    background-color: #0284C7;
    color: #FFFFFF;
    font-weight: bold;
}
QStatusBar {
    background-color: #0B1120;
    color: #CBD5E1;
    border-top: 1px solid #1E293B;
}
)";
}

int main(int argc, char *argv[]) {
    QApplication app(argc, argv);
    app.setStyleSheet(kDarkCockpitStyle);

    MainWindow win;
    win.show();
    return app.exec();
}
