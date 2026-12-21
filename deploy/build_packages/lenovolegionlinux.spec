%define srcname LenovoLegionLinux
%global libname legion_linux
%global debug_package %{nil}

Summary: Control Lenovo Legion laptop
Name: python-%{srcname}
Version: 0.2.0
Release: 0
Source0: https://github.com/johnfanv2/LenovoLegionLinux/archive/refs/tags/v%{version}.tar.gz
License: GPL-2.0
Group: Development/Libraries
BuildRoot: %{_tmppath}/%{name}-%{version}-%{release}-buildroot
Prefix: %{_prefix}
BuildRequires:  python3-devel
BuildRequires:  python3-setuptools
BuildRequires:  python3-wheel
BuildRequires:  python3-pip
BuildRequires:  make
BuildRequires:  clang
BuildRequires:  gcc
BuildRequires:  inih-devel
BuildRequires:  systemd-rpm-macros
Vendor: johnfan <johnfan@example.org>
Packager: Gonçalo Negrier Duarte <gonegrier.duarte@gamil.com>
Url: https://github.com/johnfanv2/LenovoLegionLinux

Requires:     PyQt6
Requires:     python-yaml
Requires:     python-argcomplete
Requires:     python-darkdetect
Requires:     python3-pillow

%description
See documenation of LenovoLegionLinux

%prep
%autosetup -p1 -n %{srcname}-%{version}
cd python/legion_linux
sed -i "s/version = _VERSION/version = %{version}/g" setup.cfg

%build
cd python/legion_linux
%pyproject_wheel
cd legion_linux/extra/service/legiond
make

%install
%pyproject_install
%pyproject_save_files legion_linux

mkdir -p %{buildroot}%{_unitdir}
install -D -m 0644 %{_builddir}/%{srcname}-%{version}/python/legion_linux/legion_linux/extra/service/legiond.service %{buildroot}%{_unitdir}/legiond.service
install -D -m 0644 %{_builddir}/%{srcname}-%{version}/python/legion_linux/legion_linux/extra/service/legiond-onresume.service %{buildroot}%{_unitdir}/legiond-onresume.service
install -D -m 0644 %{_builddir}/%{srcname}-%{version}/python/legion_linux/legion_linux/extra/service/legiond-cpuset.service %{buildroot}%{_unitdir}/legiond-cpuset.service
install -D -m 0644 %{_builddir}/%{srcname}-%{version}/python/legion_linux/legion_linux/extra/service/legiond-cpuset.timer %{buildroot}%{_unitdir}/legiond-cpuset.timer

mkdir -p %{buildroot}%{_bindir}
install -D -m 0755 %{_builddir}/%{srcname}-%{version}/python/legion_linux/legion_linux/extra/service/legiond/legiond-ctl %{buildroot}%{_bindir}/legiond-ctl
install -D -m 0755 %{_builddir}/%{srcname}-%{version}/python/legion_linux/legion_linux/extra/service/legiond/legiond %{buildroot}%{_bindir}/legiond

# Remove debug files
rm -rf %{buildroot}/usr/lib/debug

%files -n python-%{srcname}
%doc README.md
%license LICENSE
%{python3_sitelib}/%{libname}
%{python3_sitelib}/%{libname}-%{version}.dist-info
%{_bindir}/legion_cli
%{_bindir}/legion_gui
%{_datadir}/applications/legion_gui.desktop
%{_datadir}/legion_linux/legiond.ini
%{_datadir}/legion_linux/balanced-ac.yaml
%{_datadir}/legion_linux/balanced-battery.yaml
%{_datadir}/legion_linux/balanced-performance-ac.yaml
%{_datadir}/legion_linux/balanced-performance-battery.yaml
%{_datadir}/legion_linux/extreme-ac.yaml
%{_datadir}/legion_linux/performance-ac.yaml
%{_datadir}/legion_linux/performance-battery.yaml
%{_datadir}/legion_linux/quiet-ac.yaml
%{_datadir}/legion_linux/quiet-battery.yaml
%{_datadir}/pixmaps/legion_logo.png
%{_datadir}/pixmaps/legion_logo_dark.png
%{_datadir}/pixmaps/legion_logo_light.png
%{_datadir}/polkit-1/actions/legion_cli.policy
%{_datadir}/polkit-1/actions/legion_gui.policy
%{_bindir}/legiond
%{_bindir}/legiond-ctl
%{_unitdir}/legiond-cpuset.service
%{_unitdir}/legiond-cpuset.timer
%{_unitdir}/legiond-onresume.service
%{_unitdir}/legiond.service

%exclude /usr/lib/debug

%post
echo "If first install, copy /usr/share/legion_linux folder to /etc/legion_linux.\n"
echo "Command: sudo cp -r /usr/share/legion_linux /etc/legion_linux"

%preun
echo "After uninstall you can remover /etc/legion_linux to get rid of the configuration file!"

%changelog
* Mon Dec 21 2026 github-actions <actions@github.com> - 0.2.0
- 0.2.0 release of LenovoLegionLinux.
* Fri Dec 11 2026 github-actions <actions@github.com> - 0.1.11
- 0.1.11 release of LenovoLegionLinux.
* Thu Dec 03 2026 github-actions <actions@github.com> - 0.1.10
- 0.1.10 release of LenovoLegionLinux.
* Tue Nov 24 2026 github-actions <actions@github.com> - 0.1.9
- 0.1.9 release of LenovoLegionLinux.
* Mon Nov 16 2026 github-actions <actions@github.com> - 0.1.8
- 0.1.8 release of LenovoLegionLinux.
* Fri Nov 13 2026 github-actions <actions@github.com> - 0.1.7
- 0.1.7 release of LenovoLegionLinux.
* Fri Nov 13 2026 github-actions <actions@github.com> - 0.1.6
- 0.1.6 release of LenovoLegionLinux.
* Fri Oct 30 2026 github-actions <actions@github.com> - 0.1.5
- 0.1.5 release of LenovoLegionLinux.
* Mon Oct 19 2026 github-actions <actions@github.com> - 0.1.4
- 0.1.4 release of LenovoLegionLinux.
* Wed Oct 14 2026 github-actions <actions@github.com> - 0.1.3
- 0.1.3 release of LenovoLegionLinux.
* Mon Oct 12 2026 github-actions <actions@github.com> - 0.1.2
- 0.1.2 release of LenovoLegionLinux.
* Mon Oct 12 2026 github-actions <actions@github.com> - 0.1.1
- 0.1.1 release of LenovoLegionLinux.
* Sat Oct 10 2026 github-actions <actions@github.com> - 0.1.0
- 0.1.0 release of LenovoLegionLinux.
* Thu Oct 08 2026 github-actions <actions@github.com> - 0.0.35
- 0.0.35 release of LenovoLegionLinux.
* Fri Oct 02 2026 github-actions <actions@github.com> - 0.0.34
- 0.0.34 release of LenovoLegionLinux.
* Mon Sep 28 2026 github-actions <actions@github.com> - 0.0.33
- 0.0.33 release of LenovoLegionLinux.
* Wed Sep 23 2026 github-actions <actions@github.com> - 0.0.32
- 0.0.32 release of LenovoLegionLinux.
* Mon Sep 21 2026 github-actions <actions@github.com> - 0.0.31
- 0.0.31 release of LenovoLegionLinux.
* Thu Sep 17 2026 github-actions <actions@github.com> - 0.0.30
- 0.0.30 release of LenovoLegionLinux.
* Wed Sep 16 2026 github-actions <actions@github.com> - 0.0.29
- 0.0.29 release of LenovoLegionLinux.
* Mon Sep 14 2026 github-actions <actions@github.com> - 0.0.28
- 0.0.28 release of LenovoLegionLinux.
* Mon Sep 14 2026 github-actions <actions@github.com> - 0.0.27
- 0.0.27 release of LenovoLegionLinux.
* Fri Sep 11 2026 github-actions <actions@github.com> - 0.0.26
- 0.0.26 release of LenovoLegionLinux.
* Mon Sep 07 2026 github-actions <actions@github.com> - 0.0.25
- 0.0.25 release of LenovoLegionLinux.
* Thu Sep 03 2026 github-actions <actions@github.com> - 0.0.24
- 0.0.24 release of LenovoLegionLinux.
* Tue Sep 01 2026 github-actions <actions@github.com> - 0.0.23
- 0.0.23 release of LenovoLegionLinux.
* Sat Aug 15 2026 github-actions <actions@github.com> - 0.0.22
- 0.0.22 release of LenovoLegionLinux.
* Fri Aug 07 2026 Gonçalo Negrier Duarte <gonegrier.duarte@gmail.com> - 0.0.21
- 0.0.21 release; add python3-pillow dependency.

* Mon Apr 8 2024 Gonçalo Negrier Duarte <gonegrier.duarte@gmail.com> - 0.0.15
- Various fix to the gui and migrate to legiond daemon
