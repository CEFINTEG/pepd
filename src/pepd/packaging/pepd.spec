%global debug_package %{nil}
%global __brp_mangle_shebangs %{nil}
%global __brp_python_bytecompile %{nil}

Name:		pepd
Version:	%{?_version}%{!?_version:0.8.0}
Release:	1%{?dist}
Summary:	Policy Enforcement Point Daemon (PEPD)
License:	Proprietary
Source0:	%{name}-%{version}.tar.gz

AutoReqProv:	no
Requires:	python3
Requires:	systemd

%description
Policy Enforcement Point Daemon (pepd) built with uv/wheel and venv.

%prep
%setup -q

%build
# whl
python3 -m venv venv_build
./venv_build/bin/pip install --no-index --find-links=wheels wheels/*.whl

# venv
find venv_build -type f -exec sed -i "s|$(pwd)/venv_build|/opt/SVztn/.venv|g" {} +

%install
rm -rf %{buildroot}

install -d -m 0755 %{buildroot}/opt/SVztn/bin
install -d -m 0755 %{buildroot}/opt/SVztn/.venv
install -d -m 0755 %{buildroot}/opt/SVztn/config
install -d -m 0755 %{buildroot}/opt/SVztn/share
install -d -m 0750 %{buildroot}/opt/SVztn/share/credentials
install -d -m 0750 %{buildroot}/opt/SVztn/var
install -d -m 0755 %{buildroot}/var/log/SVztn
install -d -m 0755 %{buildroot}%{_unitdir}

find venv_build -name "__pycache__" -type d -exec rm -rf {} +
find venv_build -name "*.pyc" -delete
find venv_build -name "*.pyo" -delete
cp -a venv_build/* %{buildroot}/opt/SVztn/.venv/
# OpenAPI定義
PY_VER=$(python3 -c 'import sys; print(f"{sys.version_info.major}.{sys.version_info.minor}")')
install -d -m 0755 %{buildroot}/opt/SVztn/.venv/lib/python${PY_VER}/config
install -m 0644 config/connexion.yaml %{buildroot}/opt/SVztn/.venv/lib/python${PY_VER}/config/connexion.yaml
install -m 0644 config/connexion.yaml %{buildroot}/opt/SVztn/config/connexion.yaml

# 起動スクリプト・トークン更新スクリプト・設定・systemd定義
install -m 0755 packaging/pepd %{buildroot}/opt/SVztn/bin/pepd
install -m 0755 packaging/pepd-refresh-token %{buildroot}/opt/SVztn/bin/pepd-refresh-token
install -m 0640 config/pep-config.yaml %{buildroot}/opt/SVztn/share/pep-config.yaml
install -m 0644 packaging/pepd.service %{buildroot}%{_unitdir}/pepd.service
install -m 0644 packaging/pepd-token-refresh.service %{buildroot}%{_unitdir}/pepd-token-refresh.service
install -m 0644 packaging/pepd-token-refresh.timer %{buildroot}%{_unitdir}/pepd-token-refresh.timer

%post
%systemd_post pepd.service pepd-token-refresh.timer
systemctl daemon-reload >/dev/null 2>&1 || :
systemctl enable pepd-token-refresh.timer >/dev/null 2>&1 || :

%preun
%systemd_preun pepd.service pepd-token-refresh.timer pepd-token-refresh.service

%postun
%systemd_postun_with_restart pepd.service pepd-token-refresh.timer
systemctl daemon-reload >/dev/null 2>&1 || :

%files
%defattr(-,root,root,-)
/opt/SVztn/bin/pepd
/opt/SVztn/bin/pepd-refresh-token
/opt/SVztn/.venv
/opt/SVztn/config/connexion.yaml
%config(noreplace) %attr(0640,root,root) /opt/SVztn/share/pep-config.yaml
%dir %attr(0755,root,root) /opt/SVztn/share
%dir %attr(0750,root,root) /opt/SVztn/share/credentials
%dir %attr(0750,root,root) /opt/SVztn/var
%dir %attr(0755,root,root) /var/log/SVztn
%{_unitdir}/pepd.service
%{_unitdir}/pepd-token-refresh.service
%{_unitdir}/pepd-token-refresh.timer

%changelog
* Fri Oct 16 2026 Developer - 0.8.0-1
- Build RPM using pyproject.toml, wheel, and venv
