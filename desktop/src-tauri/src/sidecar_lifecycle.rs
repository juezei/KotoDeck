use std::io;
use std::mem::size_of;
use std::os::windows::io::{AsRawHandle, FromRawHandle, OwnedHandle};
use std::os::windows::process::{ChildExt, CommandExt};
use std::process::{Command, Stdio};
use std::thread;
use std::time::{Duration, Instant};
use windows::core::{BOOL, PCWSTR};
use windows::Win32::Foundation::HANDLE;
use windows::Win32::System::JobObjects::{
    AssignProcessToJobObject, CreateJobObjectW, IsProcessInJob,
    JobObjectBasicAccountingInformation, JobObjectExtendedLimitInformation,
    QueryInformationJobObject, SetInformationJobObject, TerminateJobObject,
    JOBOBJECT_BASIC_ACCOUNTING_INFORMATION, JOBOBJECT_EXTENDED_LIMIT_INFORMATION,
    JOB_OBJECT_LIMIT_BREAKAWAY_OK, JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE,
};
use windows::Win32::System::Threading::{
    OpenProcess, ResumeThread, CREATE_NO_WINDOW, CREATE_SUSPENDED,
    PROCESS_QUERY_LIMITED_INFORMATION,
};

pub(super) struct Sidecar {
    job: OwnedHandle,
}

impl Sidecar {
    fn handle(&self) -> HANDLE {
        HANDLE(self.job.as_raw_handle())
    }

    pub(super) fn spawn(mut command: Command) -> io::Result<Self> {
        // A private, non-inheritable job stays valid even after a bootloader exits.
        let job = unsafe { CreateJobObjectW(None, PCWSTR::null())? };
        let sidecar = Self {
            job: unsafe { OwnedHandle::from_raw_handle(job.0) },
        };
        let mut limits = JOBOBJECT_EXTENDED_LIMIT_INFORMATION::default();
        // Games and upgrade scripts explicitly request breakaway. Workers stay in the job.
        limits.BasicLimitInformation.LimitFlags =
            JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE | JOB_OBJECT_LIMIT_BREAKAWAY_OK;
        unsafe {
            SetInformationJobObject(
                job,
                JobObjectExtendedLimitInformation,
                std::ptr::from_ref(&limits).cast(),
                size_of::<JOBOBJECT_EXTENDED_LIMIT_INFORMATION>() as u32,
            )?;
        }

        // The shell plugin defaults to pipes. No receiver drains them on this path.
        let mut child = command
            .env("KOTODECK_SIDECAR_JOB", "1")
            .stdin(Stdio::null())
            .stdout(Stdio::null())
            .stderr(Stdio::null())
            .creation_flags(CREATE_NO_WINDOW.0 | CREATE_SUSPENDED.0)
            .spawn()?;
        let process = HANDLE(child.as_raw_handle());
        if let Err(err) = unsafe { AssignProcessToJobObject(job, process) } {
            // Still suspended and outside the job. Only its own handle is safe to kill.
            child.kill()?;
            child.wait()?;
            return Err(err.into());
        }
        let main_thread = HANDLE(child.main_thread_handle().as_raw_handle());
        if unsafe { ResumeThread(main_thread) } == u32::MAX {
            // Closing the job also handles failed startup and abnormal desktop exit.
            return Err(io::Error::last_os_error());
        }
        Ok(sidecar)
    }

    pub(super) fn owns_process(&self, pid: u32) -> io::Result<bool> {
        // PyInstaller may delegate the listener to a worker in the same private job.
        let process = unsafe { OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, false, pid)? };
        let process = unsafe { OwnedHandle::from_raw_handle(process.0) };
        let mut member = BOOL::default();
        unsafe {
            IsProcessInJob(
                HANDLE(process.as_raw_handle()),
                Some(self.handle()),
                &mut member,
            )?;
        }
        Ok(member.as_bool())
    }

    pub(super) fn active_processes(&self) -> io::Result<u32> {
        let mut info = JOBOBJECT_BASIC_ACCOUNTING_INFORMATION::default();
        unsafe {
            QueryInformationJobObject(
                Some(self.handle()),
                JobObjectBasicAccountingInformation,
                std::ptr::from_mut(&mut info).cast(),
                size_of::<JOBOBJECT_BASIC_ACCOUNTING_INFORMATION>() as u32,
                None,
            )?;
        }
        Ok(info.ActiveProcesses)
    }

    pub(super) fn kill(self) -> io::Result<()> {
        unsafe { TerminateJobObject(self.handle(), 1)? };
        let deadline = Instant::now() + Duration::from_secs(2);
        while self.active_processes()? != 0 {
            if Instant::now() >= deadline {
                return Err(io::Error::new(
                    io::ErrorKind::TimedOut,
                    "Sidecar job still active",
                ));
            }
            thread::sleep(Duration::from_millis(10));
        }
        Ok(())
    }
}

#[cfg(test)]
pub(super) fn start_sleeping_command() -> Sidecar {
    let mut command = Command::new("cmd.exe");
    command.args(["/D", "/C", "ping -n 30 127.0.0.1 > NUL"]);
    Sidecar::spawn(command).expect("start isolated process tree")
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn sidecar_job_terminates_descendants_and_preserves_unrelated_processes() {
        let sidecar = start_sleeping_command();
        let unrelated = start_sleeping_command();
        let deadline = Instant::now() + Duration::from_secs(5);
        while sidecar.active_processes().unwrap() < 2 && Instant::now() < deadline {
            thread::sleep(Duration::from_millis(20));
        }
        assert!(sidecar.active_processes().unwrap() >= 2);
        let observer = Sidecar {
            job: sidecar.job.try_clone().unwrap(),
        };
        sidecar.kill().unwrap();
        assert_eq!(observer.active_processes().unwrap(), 0);
        assert!(unrelated.active_processes().unwrap() > 0);
        unrelated.kill().unwrap();
    }
}
