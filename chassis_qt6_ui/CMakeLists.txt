cmake_minimum_required(VERSION 3.16)
project(chassis_qt6_ui VERSION 1.0.0 LANGUAGES CXX)

set(CMAKE_CXX_STANDARD 17)
set(CMAKE_CXX_STANDARD_REQUIRED ON)
set(CMAKE_AUTOMOC ON)

find_package(Qt6 6.0 REQUIRED COMPONENTS Core Gui Widgets Network)

add_executable(chassis_qt6_ui
    src/main.cpp
    src/chassis_client.h
    src/chassis_client.cpp
    src/cockpit_widgets.h
    src/cockpit_widgets.cpp
    src/main_window.h
    src/main_window.cpp
)

target_link_libraries(chassis_qt6_ui PRIVATE
    Qt6::Core
    Qt6::Gui
    Qt6::Widgets
    Qt6::Network
)
