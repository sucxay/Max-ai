#import <AVFoundation/AVFoundation.h>
#import <Foundation/Foundation.h>
#import <Carbon/Carbon.h>
#include <Python.h>
#include <unistd.h>

static PyObject *microphone_status(PyObject *self, PyObject *unused) {
    return PyLong_FromLong([AVCaptureDevice authorizationStatusForMediaType:AVMediaTypeAudio]);
}

static PyObject *request_microphone(PyObject *self, PyObject *callback) {
    if (!PyCallable_Check(callback)) {
        PyErr_SetString(PyExc_TypeError, "Expected a callable");
        return NULL;
    }
    Py_INCREF(callback);
    [AVCaptureDevice requestAccessForMediaType:AVMediaTypeAudio completionHandler:^(BOOL granted) {
        PyGILState_STATE state = PyGILState_Ensure();
        PyObject *result = PyObject_CallOneArg(callback, granted ? Py_True : Py_False);
        if (result == NULL) PyErr_WriteUnraisable(callback);
        Py_XDECREF(result);
        Py_DECREF(callback);
        PyGILState_Release(state);
    }];
    Py_RETURN_NONE;
}

static OSStatus toggle_panel(EventHandlerCallRef next, EventRef event, void *context) {
    EventHotKeyID key;
    if (GetEventParameter(event, kEventParamDirectObject, typeEventHotKeyID,
                          NULL, sizeof(key), NULL, &key) != noErr ||
        key.signature != 'MaxV' || key.id != 1) return eventNotHandledErr;

    PyGILState_STATE state = PyGILState_Ensure();
    PyObject *callback = (PyObject *)context;
    PyObject *result = PyObject_CallNoArgs(callback);
    if (!result) PyErr_WriteUnraisable(callback);
    Py_XDECREF(result);
    PyGILState_Release(state);
    return noErr;
}

static PyObject *register_shortcut(PyObject *self, PyObject *callback) {
    EventHotKeyRef shortcut;
    EventHotKeyID key = {'MaxV', 1};
    EventTypeSpec type = {kEventClassKeyboard, kEventHotKeyPressed};
    EventHandlerRef handler;
    if (InstallApplicationEventHandler(toggle_panel, 1, &type, callback, &handler) != noErr)
        Py_RETURN_FALSE;
    if (RegisterEventHotKey(kVK_ANSI_M, cmdKey | optionKey | controlKey, key,
                            GetApplicationEventTarget(), 0, &shortcut) != noErr) {
        RemoveEventHandler(handler);
        Py_RETURN_FALSE;
    }
    Py_INCREF(callback);  // The handler lives for the lifetime of the app.
    Py_RETURN_TRUE;
}

static PyMethodDef methods[] = {
    {"register_shortcut", register_shortcut, METH_O, NULL},
    {"microphone_status", microphone_status, METH_NOARGS, NULL},
    {"request_microphone", request_microphone, METH_O, NULL},
    {NULL, NULL, 0, NULL}
};

static struct PyModuleDef module = {
    PyModuleDef_HEAD_INIT, "_max_app_host", NULL, -1, methods
};

static PyObject *init_host(void) {
    return PyModule_Create(&module);
}

int main(void) {
    @autoreleasepool {
        NSBundle *bundle = [NSBundle mainBundle];
        NSString *project = [bundle objectForInfoDictionaryKey:@"MaxProjectDirectory"];
        NSString *python = [bundle objectForInfoDictionaryKey:@"MaxPythonExecutable"];
        if (!project || !python || chdir(project.fileSystemRepresentation) != 0) {
            NSLog(@"Could not locate the Max project directory");
            return 1;
        }
        if (PyImport_AppendInittab("_max_app_host", init_host) != 0) return 1;

        PyConfig config;
        PyConfig_InitPythonConfig(&config);
        config.write_bytecode = 0;
        const char *args[] = {python.fileSystemRepresentation, "-m", "cli.menu"};
        PyStatus status = PyConfig_SetBytesArgv(&config, 3, (char *const *)args);
        if (!PyStatus_Exception(status)) {
            status = PyConfig_SetBytesString(&config, &config.executable, args[0]);
        }
        if (!PyStatus_Exception(status)) status = Py_InitializeFromConfig(&config);
        PyConfig_Clear(&config);
        if (PyStatus_Exception(status)) Py_ExitStatusException(status);
        return Py_RunMain();
    }
}
