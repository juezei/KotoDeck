use std::mem::size_of;
use std::os::windows::io::AsRawHandle;
use std::os::windows::process::{ChildExt, CommandExt};
use std::process::{Child, Command};
use std::thread;
use std::time::{Duration, Instant};
use windows::core::PCWSTR;
use windows::Win32::Foundation::{CloseHandle, HANDLE};
use windows::Win32::System::JobObjects::{
    AssignProcessToJobObject, CreateJobObjectW, JobObjectBasicAccountingInformation,
    QueryInformationJobObject, TerminateJobObject, JOBOBJECT_BASIC_ACCOUNTING_INFORMATION,
};
use windows::Win32::System::Threading::{ResumeThread, CREATE_NO_WINDOW, CREATE_SUSPENDED};

fn start_sleeping_command(suspended: bool) -> Child {
    let mut command = Command::new("cmd.exe");
    command.args(["/D", "/C", "ping -n 30 127.0.0.1 > NUL"]);
    command.creation_flags(CREATE_NO_WINDOW.0 | if suspended { CREATE_SUSPENDED.0 } else { 0 });
    command.spawn().expect("start isolated process fixture")
}

fn active_processes(job: HANDLE) -> u32 {
    let mut info = JOBOBJECT_BASIC_ACCOUNTING_INFORMATION::default();
    unsafe {
        QueryInformationJobObject(
            Some(job),
            JobObjectBasicAccountingInformation,
            (&mut info as *mut JOBOBJECT_BASIC_ACCOUNTING_INFORMATION).cast(),
            size_of::<JOBOBJECT_BASIC_ACCOUNTING_INFORMATION>() as u32,
            None,
        )
        .expect("query Job Object process count");
    }
    info.ActiveProcesses
}

#[test]
fn sidecar_job_terminates_descendants_and_preserves_unrelated_processes() {
    let job =
        unsafe { CreateJobObjectW(None, PCWSTR::null()).expect("create isolated Job Object") };
    let mut sidecar = start_sleeping_command(true);
    let assignment = unsafe { AssignProcessToJobObject(job, HANDLE(sidecar.as_raw_handle() as _)) };
    assert!(
        assignment.is_ok(),
        "assign suspended Sidecar to its Job Object"
    );
    let main_thread = HANDLE(sidecar.main_thread_handle().as_raw_handle() as _);
    unsafe { ResumeThread(main_thread) };

    let mut unrelated = start_sleeping_command(false);
    let deadline = Instant::now() + Duration::from_secs(5);
    while active_processes(job) < 2 && Instant::now() < deadline {
        thread::sleep(Duration::from_millis(50));
    }
    let members_before_exit = active_processes(job);

    unsafe { TerminateJobObject(job, 1).expect("terminate Sidecar process tree") };
    let _ = sidecar.wait();
    let unrelated_is_alive = unrelated
        .try_wait()
        .expect("poll unrelated process")
        .is_none();
    let members_after_exit = active_processes(job);
    unsafe { CloseHandle(job).expect("close isolated Job Object") };
    assert!(
        unrelated_is_alive,
        "cleanup must preserve another process instance"
    );
    assert!(
        members_before_exit >= 2,
        "the fixture must include a descendant"
    );
    assert_eq!(members_after_exit, 0, "all Sidecar descendants must exit");
    if unrelated_is_alive {
        let _ = unrelated.kill();
        let _ = unrelated.wait();
    }
}
