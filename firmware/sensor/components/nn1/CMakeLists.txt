# Модель field-norm и golden vectors лежат рядом с компонентом, в model/.
# Копия совпадает с ml/models/nn1_fieldnorm/, чтобы сборка не зависела от каталога вне firmware/sensor.
get_filename_component(NN1_MODEL_DIR "${CMAKE_CURRENT_LIST_DIR}/model" ABSOLUTE)
set(NN1_MODEL_FILE "${NN1_MODEL_DIR}/nn1_fieldnorm.espdl")

idf_component_register(
    SRCS "nn1.cpp"
    INCLUDE_DIRS "."
    REQUIRES esp-dl dsp
)

if(NOT CMAKE_BUILD_EARLY_EXPANSION)
    idf_build_get_property(component_targets __COMPONENT_TARGETS)
    if("___idf_espressif__esp-dl" IN_LIST component_targets)
        idf_component_get_property(espdl_dir espressif__esp-dl COMPONENT_DIR)
    elseif("___idf_esp-dl" IN_LIST component_targets)
        idf_component_get_property(espdl_dir esp-dl COMPONENT_DIR)
    endif()
    set(cmake_dir ${espdl_dir}/fbs_loader/cmake)
    include(${cmake_dir}/utilities.cmake)

    if(NOT EXISTS "${NN1_MODEL_FILE}")
        message(FATAL_ERROR "нет модели ${NN1_MODEL_FILE}")
    endif()
    # Во flash в составе приложения (rodata), с выравниванием, которого требует ESP-DL.
    target_add_aligned_binary_data(${COMPONENT_LIB} "${NN1_MODEL_FILE}" BINARY)

    if(CONFIG_SENSOR_GOLDEN_SELFTEST)
        foreach(n RANGE 0 19)
            if(n LESS 10)
                set(id "0${n}")
            else()
                set(id "${n}")
            endif()
            target_add_binary_data(${COMPONENT_LIB} "${NN1_MODEL_DIR}/golden_vectors/${id}_input_int8.npy" BINARY)
            target_add_binary_data(${COMPONENT_LIB} "${NN1_MODEL_DIR}/golden_vectors/${id}_output_int8.npy" BINARY)
        endforeach()
    endif()
endif()
