<?php
# Appended to LocalSettings.php by wiki-init.sh (rights-proof overlay only).
wfLoadExtension( 'OAuth' );
$wgMWOAuthCentralWiki = false;
$wgMWOAuthSecureTokenTransfer = false;
$wgOAuth2PrivateKey = '/var/www/data/oauth2.key';
$wgOAuth2PublicKey = '/var/www/data/oauth2.pub';
$wgGroupPermissions['sysop']['mwoauthproposeconsumer'] = true;
$wgGroupPermissions['sysop']['mwoauthmanageconsumer'] = true;
$wgGroupPermissions['user']['mwoauthmanagemygrants'] = true;
