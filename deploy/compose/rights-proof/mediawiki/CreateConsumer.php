<?php
/**
 * Registers and approves the confidential OAuth 2.0 consumer of the wiki MCP
 * server (authorization_code + refresh_token, callback
 * <MCP_BASE_URL>/wiki/link/callback) and writes client id and secret as
 * JSON. Rights-proof overlay only; adapted from the wiki server's own
 * integration test fixture.
 */

use MediaWiki\Context\RequestContext;
use MediaWiki\Extension\OAuth\Backend\Consumer;
use MediaWiki\Extension\OAuth\Backend\Utils;
use MediaWiki\Extension\OAuth\Control\ConsumerSubmitControl;
use MediaWiki\Maintenance\Maintenance;
use MediaWiki\MediaWikiServices;

require_once getenv( 'MW_INSTALL_PATH' ) . '/maintenance/Maintenance.php';

class CreateConsumer extends Maintenance {
	public function __construct() {
		parent::__construct();
		$this->requireExtension( 'OAuth' );
		$this->addOption( 'callback', 'Callback URL', true, true );
		$this->addOption( 'output', 'JSON output file', true, true );
	}

	public function execute() {
		$user = MediaWikiServices::getInstance()->getUserFactory()->newFromName( 'Admin' );
		$user->setEmail( 'admin@rights-proof.test' );
		$user->confirmEmail();
		$user->saveSettings();
		$context = RequestContext::getMain();
		$context->setUser( $user );
		$dbw = Utils::getCentralDB( DB_PRIMARY );

		$proposal = ( new ConsumerSubmitControl( $context, [
			'action' => 'propose',
			'name' => 'papaia-studio-rights-proof',
			'version' => '1.0',
			'description' => 'Wiki MCP server of the rights-proof overlay',
			'callbackUrl' => $this->getOption( 'callback' ),
			'callbackIsPrefix' => false,
			'oauthVersion' => Consumer::OAUTH_VERSION_2,
			'oauth2IsConfidential' => true,
			'oauth2GrantTypes' => [ 'authorization_code', 'refresh_token' ],
			'grants' => json_encode( [ 'basic', 'editpage', 'createeditmovepage' ] ),
			'granttype' => 'normal',
			'ownerOnly' => false,
			'email' => 'admin@rights-proof.test',
			'wiki' => '*',
			'rsaKey' => '',
			'agreement' => true,
			'restrictions' => MWRestrictions::newDefault(),
			'ignorewarnings' => true,
		], $dbw ) )->submit();
		if ( !$proposal->isGood() ) {
			$this->fatalError( 'propose failed: ' . $proposal->getMessage()->text() );
		}
		$consumer = $proposal->value['result']['consumer'];

		$approval = ( new ConsumerSubmitControl( $context, [
			'action' => 'approve',
			'consumerKey' => $consumer->getConsumerKey(),
			'reason' => 'rights proof',
			'changeToken' => $consumer->getChangeToken( $context ),
			'suppress' => 0,
		], $dbw ) )->submit();
		if ( !$approval->isGood() ) {
			$this->fatalError( 'approve failed: ' . $approval->getMessage()->text() );
		}

		file_put_contents( $this->getOption( 'output' ), json_encode( [
			'client_id' => $consumer->getConsumerKey(),
			'client_secret' => Utils::hmacDBSecret( $consumer->getSecretKey() ),
		] ) );
	}
}

$maintClass = CreateConsumer::class;
require_once RUN_MAINTENANCE_IF_MAIN;
