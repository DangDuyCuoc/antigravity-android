package com.tinyasr.app;

public class TinyAsrNative {
    static {
        System.loadLibrary("tinyasr_jni");
    }

    public static native int nativeVersion();
    public static native String nativeLastError();

    public static native long nativeLoadModel(String asrPath, String vadPath, String paraPath);
    public static native void nativeFreeModel(long modelHandle);

    public static native long nativeSessionNew(long modelHandle, String lang, int beam, boolean lowCpu);
    public static native String nativeSessionPush(long sessionHandle, float[] pcm, int length);
    public static native String nativeSessionFinish(long sessionHandle);
    public static native void nativeSessionFree(long sessionHandle);

    public static native long nativeFileNew(long modelHandle, String lang, int beam);
    public static native void nativeFilePush(long fileHandle, float[] pcm, int length);
    public static native void nativeFileFinish(long fileHandle);
    public static native String nativeFileNext(long fileHandle);
    public static native void nativeFileFree(long fileHandle);
}
